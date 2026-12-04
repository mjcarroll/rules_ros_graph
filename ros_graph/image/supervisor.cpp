// Starts the processes of a graph and stops them all when one exits.
// The command file has one process per line, arguments separated by tabs.
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cstdio>
#include <fstream>
#include <set>
#include <sstream>
#include <string>
#include <vector>

int main(int argc, char ** argv)
{
  if (argc != 2) {
    std::fprintf(stderr, "usage: %s <commands>\n", argv[0]);
    return 2;
  }
  // Block the signals and collect them with sigwait, so none is lost between checks.
  sigset_t signals, previous;
  sigemptyset(&signals);
  for (int signal : {SIGINT, SIGTERM, SIGCHLD}) {
    sigaddset(&signals, signal);
  }
  sigprocmask(SIG_BLOCK, &signals, &previous);

  std::set<pid_t> children;
  std::ifstream commands(argv[1]);
  for (std::string line; std::getline(commands, line); ) {
    std::vector<std::string> words;
    std::istringstream stream(line);
    for (std::string word; std::getline(stream, word, '\t'); ) {
      words.push_back(word);
    }
    if (words.empty()) {
      continue;
    }
    const pid_t pid = fork();
    if (pid == 0) {
      sigprocmask(SIG_SETMASK, &previous, nullptr);
      std::vector<char *> args;
      for (auto & word : words) {
        args.push_back(word.data());
      }
      args.push_back(nullptr);
      execv(args[0], args.data());
      std::perror(args[0]);
      _exit(127);
    }
    if (pid < 0) {
      std::perror("fork");
      break;
    }
    children.insert(pid);
  }
  if (children.empty()) {
    std::fprintf(stderr, "supervisor: nothing to run\n");
    return 2;
  }

  bool stopping = false;
  int result = 0;
  const auto stop = [&](int signal) {
      stopping = true;
      for (pid_t child : children) {
        kill(child, signal);
      }
    };
  while (!children.empty()) {
    int signal = 0;
    sigwait(&signals, &signal);
    if (signal == SIGALRM) {
      stop(SIGKILL);
    } else if (signal != SIGCHLD) {
      stop(SIGINT);
    }
    int status = 0;
    for (pid_t pid; (pid = waitpid(-1, &status, WNOHANG)) > 0; ) {
      if (children.erase(pid) && !stopping) {
        // A node must not die on its own, even with a zero status.
        std::fprintf(stderr, "supervisor: process %d exited, stopping the rest\n", pid);
        result = 1;
        stop(SIGINT);
      }
    }
    if (stopping && !children.empty()) {
      sigaddset(&signals, SIGALRM);
      sigprocmask(SIG_BLOCK, &signals, nullptr);
      alarm(8);
    }
  }
  return result;
}
