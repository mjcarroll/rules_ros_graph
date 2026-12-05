// Starts the processes of a graph, stops them all when one exits, and serves
// /livez, /readyz and /metrics (port ROS_GRAPH_HTTP_PORT, default 8080).
#include <arpa/inet.h>
#include <netinet/in.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include "compare.hpp"
#include "manage.hpp"
#include "rclcpp/rclcpp.hpp"

namespace
{

struct Process
{
  std::string node;
  bool up;
};

std::mutex mutex;
std::map<pid_t, Process> processes;
std::vector<ros_graph::Difference> differences;
bool checked = false;
std::atomic<bool> stopping{false};
std::string digest;

// Look at the live graph. Nodes the graph does not declare are ignored.
void check(
  rclcpp::Node & node, const ros_graph::Graph & expected, const std::vector<std::string> & containers,
  const std::vector<std::string> & inactive)
{
  ros_graph::Graph observed;
  std::map<std::string, int> instances;
  for (const auto & [name, ns] : node.get_node_graph_interface()->get_node_names_and_namespaces()) {
    ++instances[(ns == "/" ? "" : ns) + "/" + name];
  }
  for (const auto & [topic, types] : node.get_topic_names_and_types()) {
    const auto add = [&, &topic = topic](const char * section, const auto & endpoints) {
        for (const auto & info : endpoints) {
          const auto ns = info.node_namespace();
          const auto fqn = (ns == "/" ? "" : ns) + "/" + info.node_name();
          const auto qos = info.qos_profile();
          auto & endpoint = observed[fqn][{section, topic}];
          endpoint.type = info.topic_type();
          endpoint.reliability = qos.reliability() == rclcpp::ReliabilityPolicy::Reliable ? "RELIABLE" :
            qos.reliability() == rclcpp::ReliabilityPolicy::BestEffort ? "BEST_EFFORT" : "";
          endpoint.durability = qos.durability() == rclcpp::DurabilityPolicy::Volatile ? "VOLATILE" :
            qos.durability() == rclcpp::DurabilityPolicy::TransientLocal ? "TRANSIENT_LOCAL" : "";
        }
      };
    add("pub", node.get_publishers_info_by_topic(topic));
    add("sub", node.get_subscriptions_info_by_topic(topic));
  }
  for (const auto & [fqn, interface] : expected) {
    if (!instances.count(fqn)) {
      continue;
    }
    const auto slash = fqn.rfind('/');
    try {
      const auto services = node.get_node_graph_interface()->get_service_names_and_types_by_node(
        fqn.substr(slash + 1), slash == 0 ? "/" : fqn.substr(0, slash));
      for (const auto & [service, types] : services) {
        observed[fqn][{"srv", service}].type = types.empty() ? "" : types.front();
      }
    } catch (const std::runtime_error &) {
      // The node left between the two queries; the next round reports it.
    }
  }
  auto result = ros_graph::compare(expected, observed, instances);
  // A container only has to be there; its own interface is not declared.
  for (const auto & fqn : containers) {
    if (!instances.count(fqn)) {
      result.push_back({"missing_node", fqn});
    }
  }
  for (const auto & detail : inactive) {
    result.push_back({"inactive", detail});
  }
  std::lock_guard<std::mutex> lock(mutex);
  const auto text = [](const auto & list) {
      std::string all;
      for (const auto & d : list) {
        all += d.kind + " " + d.detail + "\n";
      }
      return all;
    };
  if (checked && text(result) != text(differences)) {
    RCLCPP_WARN(node.get_logger(), "graph %s", result.empty() ? "matches its declaration" : ("drift:\n" + text(result)).c_str());
  }
  differences = result;
  checked = true;
}

std::string metrics()
{
  std::ostringstream out;
  out << "ros_graph_info{digest=\"" << digest << "\"} 1\n";
  const double ticks = sysconf(_SC_CLK_TCK);
  const long page = sysconf(_SC_PAGESIZE);
  std::lock_guard<std::mutex> lock(mutex);
  for (const auto & [pid, process] : processes) {
    const auto label = "{node=\"" + process.node + "\"} ";
    out << "ros_graph_process_up" << label << process.up << "\n";
    if (!process.up) {
      continue;
    }
    std::ifstream file("/proc/" + std::to_string(pid) + "/stat");
    std::string stat((std::istreambuf_iterator<char>(file)), {});
    // Fields are counted after the parenthesised name, which may hold spaces.
    std::istringstream fields(stat.substr(stat.rfind(')') + 1));
    std::vector<std::string> f;
    for (std::string word; fields >> word; ) {
      f.push_back(word);
    }
    if (f.size() > 21) {
      out << "ros_graph_process_cpu_seconds_total" << label << (std::stod(f[11]) + std::stod(f[12])) / ticks << "\n";
      out << "ros_graph_process_resident_memory_bytes" << label << std::stol(f[21]) * page << "\n";
    }
  }
  std::map<std::string, int> kinds;
  for (const char * kind : {"missing_node", "duplicate_node", "missing_endpoint", "undeclared_endpoint",
      "type_mismatch", "qos_mismatch", "inactive"})
  {
    kinds[kind] = 0;
  }
  for (const auto & d : differences) {
    ++kinds[d.kind];
  }
  for (const auto & [kind, count] : kinds) {
    out << "ros_graph_drift{kind=\"" << kind << "\"} " << count << "\n";
  }
  return out.str();
}

std::pair<int, std::string> respond(const std::string & path)
{
  if (path == "/metrics") {
    return {200, metrics()};
  }
  std::lock_guard<std::mutex> lock(mutex);
  bool alive = !stopping;
  for (const auto & [pid, process] : processes) {
    alive = alive && process.up;
  }
  if (path == "/livez") {
    return {alive ? 200 : 503, alive ? "ok\n" : "a process is not running\n"};
  }
  if (path == "/readyz") {
    std::string problems = checked ? "" : "graph not checked yet\n";
    for (const auto & d : differences) {
      problems += d.kind + " " + d.detail + "\n";
    }
    if (!alive) {
      problems += "a process is not running\n";
    }
    return {problems.empty() ? 200 : 503, problems.empty() ? "ok\n" : problems};
  }
  return {404, "not found\n"};
}

int listen_on(int port)
{
  const int server = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
  const int yes = 1;
  setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes));
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_ANY);
  address.sin_port = htons(port);
  if (bind(server, reinterpret_cast<sockaddr *>(&address), sizeof(address)) || listen(server, 8)) {
    std::perror("supervisor: cannot serve HTTP");
    std::exit(2);
  }
  return server;
}

// One request at a time is enough for probes and scrapes; timeouts stop a slow client blocking them.
void serve(int server)
{
  while (true) {
    const int client = accept4(server, nullptr, nullptr, SOCK_CLOEXEC);
    if (client < 0) {
      continue;
    }
    const timeval timeout{1, 0};
    setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
    setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
    char buffer[1024];
    const auto size = recv(client, buffer, sizeof(buffer), 0);
    if (size > 0) {
      std::istringstream request(std::string(buffer, size));
      std::string method, path;
      request >> method >> path;
      const auto [code, body] = respond(path);
      const auto reply = "HTTP/1.1 " + std::to_string(code) + (code == 200 ? " OK" : code == 404 ? " Not Found" : " Unavailable") +
        "\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: " + std::to_string(body.size()) + "\r\n\r\n" + body;
      send(client, reply.data(), reply.size(), MSG_NOSIGNAL);
    }
    close(client);
  }
}

}  // namespace

int main(int argc, char ** argv)
{
  if (argc != 4) {
    std::fprintf(stderr, "usage: %s <commands> <expected> <plan>\n", argv[0]);
    return 2;
  }
  std::ifstream expectation(argv[2]);
  std::string word;
  expectation >> word >> digest;
  const auto expected = ros_graph::parse(expectation);
  std::ifstream plan_file(argv[3]);
  auto plan = ros_graph::parse_plan(plan_file);
  const char * port = std::getenv("ROS_GRAPH_HTTP_PORT");
  const int server = listen_on(port ? std::atoi(port) : 8080);

  // Block the signals and collect them with sigwait, so none is lost between checks.
  sigset_t signals, previous;
  sigemptyset(&signals);
  for (int signal : {SIGINT, SIGTERM, SIGCHLD, SIGALRM}) {
    sigaddset(&signals, signal);
  }
  sigprocmask(SIG_BLOCK, &signals, &previous);

  // Fork everything before any thread exists.
  std::ifstream commands(argv[1]);
  for (std::string line; std::getline(commands, line); ) {
    std::vector<std::string> words;
    std::istringstream stream(line);
    for (std::string item; std::getline(stream, item, '\t'); ) {
      words.push_back(item);
    }
    if (words.size() < 2) {
      continue;
    }
    const pid_t pid = fork();
    if (pid == 0) {
      sigprocmask(SIG_SETMASK, &previous, nullptr);
      std::vector<char *> args;
      for (size_t i = 1; i < words.size(); ++i) {
        args.push_back(words[i].data());
      }
      args.push_back(nullptr);
      execv(args[0], args.data());
      std::perror(args[0]);
      _exit(127);
    }
    if (pid < 0) {
      std::perror("fork");
      return 2;  // Children get SIGKILL with the container.
    }
    processes[pid] = {words[0], true};
  }
  if (processes.empty()) {
    std::fprintf(stderr, "supervisor: nothing to run\n");
    return 2;
  }

  // Signals stay with this thread, so rclcpp must not install its own handlers.
  rclcpp::init(1, argv, rclcpp::InitOptions(), rclcpp::SignalHandlerOptions::None);
  auto node = std::make_shared<rclcpp::Node>(
    "_ros_graph_supervisor",
    rclcpp::NodeOptions().start_parameter_services(false).start_parameter_event_publisher(false).enable_rosout(false));
  std::thread(serve, server).detach();
  // Service answers arrive on this thread while the checker waits for them.
  rclcpp::executors::SingleThreadedExecutor executor;
  executor.add_node(node);
  std::thread spinner([&]() {executor.spin();});
  std::thread checker([&]() {
      while (!stopping) {
        const auto inactive = ros_graph::manage(*node, plan);
        check(*node, expected, plan.containers, inactive);
        std::this_thread::sleep_for(std::chrono::seconds(1));
      }
    });

  int result = 0;
  size_t running = processes.size();
  const auto stop = [&](int signal) {
      if (!stopping.exchange(true)) {
        alarm(8);
      }
      std::lock_guard<std::mutex> lock(mutex);
      for (const auto & [pid, process] : processes) {
        if (process.up) {
          kill(pid, signal);
        }
      }
    };
  while (running > 0) {
    int signal = 0;
    sigwait(&signals, &signal);
    if (signal == SIGALRM) {
      stop(SIGKILL);
    } else if (signal != SIGCHLD) {
      stop(SIGINT);
    }
    int status = 0;
    for (pid_t pid; (pid = waitpid(-1, &status, WNOHANG)) > 0; ) {
      bool unexpected = false;
      {
        std::lock_guard<std::mutex> lock(mutex);
        const auto found = processes.find(pid);
        if (found == processes.end() || !found->second.up) {
          continue;
        }
        found->second.up = false;
        --running;
        unexpected = !stopping;
      }
      if (unexpected) {
        // A node must not die on its own, even with a zero status.
        std::fprintf(stderr, "supervisor: process %d exited, stopping the rest\n", pid);
        result = 1;
        stop(SIGINT);
      }
    }
  }
  stopping = true;
  checker.join();
  executor.cancel();
  spinner.join();
  node.reset();
  rclcpp::shutdown();
  // The server thread is still blocked in accept; skip destructors it might use.
  std::fflush(nullptr);
  _exit(result);
}
