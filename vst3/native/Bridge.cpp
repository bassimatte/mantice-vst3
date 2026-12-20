#include "Bridge.hpp"

#include <CoreFoundation/CoreFoundation.h>
#include <cerrno>
#include <chrono>
#include <csignal>
#include <cstring>
#include <cstdlib>
#include <filesystem>
#include <fcntl.h>
#include <poll.h>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

extern CFBundleRef ghInst;

namespace Mantice {
using namespace std::chrono_literals;

std::string resourceDirectory() {
    if (!ghInst)
        return {};
    CFURLRef url = CFBundleCopyResourcesDirectoryURL(ghInst);
    if (!url)
        return {};
    std::array<UInt8, 4096> path{};
    bool success = CFURLGetFileSystemRepresentation(url, true, path.data(), path.size());
    CFRelease(url);
    return success ? reinterpret_cast<const char*>(path.data()) : std::string{};
}

namespace {
class Child {
public:
    explicit Child(std::atomic<bool>& stop) : stopping(stop) {}
    ~Child() { close(); }

    bool launch(std::string& message) {
        const auto resources = resourceDirectory();
        const auto root = resources + "/Mantice";
        const auto pythonHome = resources + "/Python";
        const auto python = pythonHome + "/bin/python3.12";
        if (resources.empty() || !std::filesystem::exists(python)) {
            message = "MANTICE’s bundled Python runtime is missing.";
            return false;
        }

        int sockets[2];
        if (socketpair(AF_UNIX, SOCK_STREAM, 0, sockets) != 0) {
            message = std::strerror(errno);
            return false;
        }
        int yes = 1;
        setsockopt(sockets[0], SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes));
        fcntl(sockets[0], F_SETFD, FD_CLOEXEC);
        fcntl(sockets[1], F_SETFD, FD_CLOEXEC);
        fcntl(sockets[0], F_SETFL, O_NONBLOCK);

        posix_spawn_file_actions_t actions;
        posix_spawn_file_actions_init(&actions);
        posix_spawn_file_actions_adddup2(&actions, sockets[1], STDIN_FILENO);
        posix_spawn_file_actions_adddup2(&actions, sockets[1], STDOUT_FILENO);
        // Keep the host's stderr if it exists. No other host descriptors are inherited.
        if (fcntl(STDERR_FILENO, F_GETFD) != -1)
        posix_spawn_file_actions_addinherit_np(&actions, STDERR_FILENO);
    else
        posix_spawn_file_actions_addopen(&actions, STDERR_FILENO, "/dev/null", O_WRONLY, 0);
        posix_spawn_file_actions_addclose(&actions, sockets[0]);
        posix_spawn_file_actions_addclose(&actions, sockets[1]);
        posix_spawnattr_t attributes;
        posix_spawnattr_init(&attributes);
        posix_spawnattr_setflags(&attributes, POSIX_SPAWN_CLOEXEC_DEFAULT);

        std::vector<std::string> variables{
            "PYTHONHOME=" + pythonHome,
            "PYTHONPATH=" + root,
            "PYTHONNOUSERSITE=1", "PYTHONDONTWRITEBYTECODE=1",
            "OPENBLAS_NUM_THREADS=1", "OMP_NUM_THREADS=1", "VECLIB_MAXIMUM_THREADS=1",
            "PATH=/usr/bin:/bin", "LC_CTYPE=UTF-8"
        };
        for (auto key : {"HOME", "TMPDIR", "MANTICE_VST3_DATA", "SSL_CERT_FILE", "FREESOUND_API_KEY"}) {
            if (const char* value = getenv(key))
                variables.emplace_back(std::string(key) + "=" + value);
        }
        std::vector<char*> environment;
        for (auto& variable : variables)
            environment.push_back(variable.data());
        environment.push_back(nullptr);

        std::vector<std::string> words{python, "-s", "-B", "-P", "-m", "vst3.worker"};
        std::vector<char*> arguments;
        for (auto& word : words)
            arguments.push_back(word.data());
        arguments.push_back(nullptr);
        const int result = posix_spawn(&pid, python.c_str(), &actions, &attributes,
                                       arguments.data(), environment.data());
        posix_spawnattr_destroy(&attributes);
        posix_spawn_file_actions_destroy(&actions);
        ::close(sockets[1]);
        if (result != 0) {
            ::close(sockets[0]);
            pid = -1;
            message = std::strerror(result);
            return false;
        }
        fd = sockets[0];
        return receive(30s) && responseError(message);
    }

    bool command(char type, const void* data, std::size_t size, std::chrono::seconds timeout = 8s) {
        std::array<char, 5> head{};
        head[0] = type;
        auto length = static_cast<uint32_t>(size);
        std::memcpy(head.data() + 1, &length, sizeof(length));
        auto deadline = std::chrono::steady_clock::now() + timeout;
        return transfer(head.data(), head.size(), true, deadline)
            && transfer(const_cast<void*>(data), size, true, deadline)
            && receive(timeout);
    }

    bool responseError(std::string& message) const {
        if (failed)
            message.assign(response.begin(), response.end());
        return !failed;
    }

    std::vector<char> response;

private:
    bool receive(std::chrono::seconds timeout) {
        auto deadline = std::chrono::steady_clock::now() + timeout;
        uint32_t length{};
        if (!transfer(&length, sizeof(length), false, deadline))
            return false;
        failed = (length & 0x80000000U) != 0;
        length &= 0x7fffffffU;
        if (length > 64 * 1024)
            return false;
        response.resize(length);
        return transfer(response.data(), response.size(), false, deadline);
    }

    bool transfer(void* bytes, std::size_t size, bool sending,
                  std::chrono::steady_clock::time_point deadline) {
        auto* current = static_cast<char*>(bytes);
        while (size && !stopping.load(std::memory_order_relaxed)
               && std::chrono::steady_clock::now() < deadline) {
            pollfd ready{fd, static_cast<short>(sending ? POLLOUT : POLLIN), 0};
            int signalled = poll(&ready, 1, 50);
            if (signalled < 0 && errno != EINTR)
                return false;
            if (signalled <= 0)
                continue;
            const auto copied = sending ? write(fd, current, size) : read(fd, current, size);
            if (copied < 0 && (errno == EINTR || errno == EAGAIN))
                continue;
            if (copied <= 0)
                return false;
            current += copied;
            size -= static_cast<std::size_t>(copied);
        }
        return size == 0;
    }

    void close() {
        if (fd >= 0)
            ::close(fd);
        if (pid <= 0)
            return;
        int status = 0;
        for (int attempt = 0; attempt < 20; ++attempt) {
            auto result = waitpid(pid, &status, WNOHANG);
            if (result == pid || (result < 0 && errno != EINTR))
                return;
            std::this_thread::sleep_for(5ms);
        }
        kill(pid, SIGKILL);
        while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    }

    std::atomic<bool>& stopping;
    int fd{-1};
    pid_t pid{-1};
    bool failed{};
};
}

Bridge::~Bridge() { stop(); }

void Bridge::start() {
    if (!thread.joinable()) {
        stopping.store(false, std::memory_order_relaxed);
        thread = std::thread([this] { run(); });
    }
}

void Bridge::stop() {
    stopping.store(true, std::memory_order_relaxed);
    if (thread.joinable())
        thread.join();
    online.store(false, std::memory_order_release);
}

void Bridge::setProgram(std::string json, bool fromHost, std::optional<std::string> assets) {
    std::lock_guard guard(lock);
    if (json.size() < 2 || json.front() != '{' || json.back() != '}')
        return;
    if (fromHost)
        projectAssets.clear();
    else if (assets && json.size() + assets->size() + 16 <= stateLimit)
        projectAssets = std::move(*assets);
    if (json.size() + projectAssets.size() + 16 > stateLimit && !projectAssets.empty())
        return;
    if (json != program || fromHost) {
        program = std::move(json);
        ++revision;
    }
    if (fromHost)
        hostRevision = revision;
}

std::string Bridge::getProgram() {
    std::lock_guard guard(lock);
    if (projectAssets.empty())
        return program;
    auto state = program;
    state.pop_back();
    if (state.size() > 1)
        state += ',';
    state += "\"assets\":";
    state += projectAssets;
    state += '}';
    return state;
}

std::string Bridge::getEditorURL() {
    std::lock_guard guard(lock);
    return editorURL;
}

std::string Bridge::getError() {
    std::lock_guard guard(lock);
    return lastError;
}

void Bridge::error(std::string message) {
    std::lock_guard guard(lock);
    lastError = std::move(message);
}

void Bridge::run() {
    std::string message;
    Child child(stopping);
    if (!child.launch(message)) {
        error(message.empty() ? "MANTICE’s audio process could not start." : message);
        return;
    }

    uint64_t sentRevision = 0;
    uint64_t processedGeneration = 0;
    while (!stopping.load(std::memory_order_relaxed)) {
        uint64_t pendingRevision, pendingHostRevision;
        std::string nextProgram;
        {
            std::lock_guard guard(lock);
            pendingRevision = revision;
            pendingHostRevision = hostRevision;
            if (pendingRevision != sentRevision)
                nextProgram = program;
        }
        if (pendingRevision != sentRevision) {
            sentRevision = pendingRevision;
            if (!child.command('S', nextProgram.data(), nextProgram.size(), 25s))
                break;
            message.clear();
            if (child.responseError(message)) {
                if (child.response.size() != sizeof(ControlValues))
                    break;
                ControlValues values;
                std::memcpy(values.data(), child.response.data(), sizeof(values));
                for (std::size_t index = 0; index < values.size(); ++index)
                    controlDefaults[index].store(values[index], std::memory_order_relaxed);
                if (pendingHostRevision)
                    restored.store(pendingHostRevision, std::memory_order_release);
                error({});
            } else {
                error(message);
            }
        }
        online.store(true, std::memory_order_release);

        if (editorRequested.exchange(false, std::memory_order_acq_rel) && getEditorURL().empty()) {
            if (!child.command('E', nullptr, 0))
                break;
            message.clear();
            if (child.responseError(message)) {
                std::lock_guard guard(lock);
                editorURL.assign(child.response.begin(), child.response.end());
            } else {
                error(message);
            }
        }

        auto* slot = requests.front();
        if (!slot) {
            std::this_thread::sleep_for(1ms);
            continue;
        }
        auto request = *slot;
        requests.pop();
        if (request.generation != generation.load(std::memory_order_acquire))
            continue;

        Audio block{};
        block.generation = request.generation;
        block.position = request.position;
        struct {
            std::array<int32_t, 4> header;
            ControlValues controls;
        } requestBody{
            {static_cast<int32_t>(quantum), static_cast<int32_t>(request.rate), request.transpose,
             (request.restart || processedGeneration != request.generation) ? 1 : 0},
            request.controls
        };
        processedGeneration = request.generation;
        if (!child.command('R', &requestBody, sizeof(requestBody)))
            break;
        message.clear();
        if (child.responseError(message)) {
            constexpr auto audioBytes = sizeof(block.samples);
            constexpr auto meterBytes = layerLimit * sizeof(float);
            if (child.response.size() != audioBytes + meterBytes + sizeof(int32_t))
                break;
            std::memcpy(block.samples.data(), child.response.data(), audioBytes);
            for (std::size_t i = 0; i < meters.size(); ++i) {
                float value;
                std::memcpy(&value, child.response.data() + audioBytes + i * sizeof(float), sizeof(float));
                meters[i].store(value, std::memory_order_relaxed);
            }
            int32_t step;
            std::memcpy(&step, child.response.data() + audioBytes + meterBytes, sizeof(step));
            journeyIndex.store(step, std::memory_order_relaxed);
        } else {
            error(message);
        }
        results.push(block);
    }
    online.store(false, std::memory_order_release);
    if (!stopping.load(std::memory_order_relaxed))
        error("MANTICE’s audio process disconnected. Reopen this plug-in instance.");
}
}
