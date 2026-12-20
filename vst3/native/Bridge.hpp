#pragma once

#include "Automation.hpp"

#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <mutex>
#include <optional>
#include <string>
#include <thread>

namespace Mantice {
constexpr unsigned quantum = 512;
constexpr unsigned latency = 4096;
constexpr unsigned scopeSize = 4096;
constexpr unsigned scopeCapacity = 4 * scopeSize;
constexpr std::size_t stateLimit = 48 * 1024 * 1024;

struct Request {
    uint64_t generation{};
    uint64_t position{};
    uint32_t rate{};
    int32_t transpose{};
    uint32_t restart{};
    ControlValues controls{};
};

struct Audio {
    uint64_t generation{};
    uint64_t position{};
    std::array<float, 2 * quantum> samples{};
};

// Exactly one producer and one consumer. A slot remains owned by the consumer
// until pop() publishes the new read cursor.
template<class Item, unsigned Capacity>
class Queue {
public:
    bool push(const Item& item) noexcept {
        auto slot = write.load(std::memory_order_relaxed);
        auto next = (slot + 1) % Capacity;
        if (next == read.load(std::memory_order_acquire))
            return false;
        items[slot] = item;
        write.store(next, std::memory_order_release);
        return true;
    }

    const Item* front() noexcept {
        auto slot = read.load(std::memory_order_relaxed);
        if (slot == write.load(std::memory_order_acquire))
            return nullptr;
        return &items[slot];
    }

    void pop() noexcept {
        auto slot = read.load(std::memory_order_relaxed);
        read.store((slot + 1) % Capacity, std::memory_order_release);
    }

private:
    std::array<Item, Capacity> items{};
    alignas(64) std::atomic<unsigned> write{};
    alignas(64) std::atomic<unsigned> read{};
};

class Bridge {
public:
    Bridge() = default;
    ~Bridge();
    void start();
    void stop();
    void setProgram(std::string json, bool fromHost, std::optional<std::string> assets = {});
    std::string getProgram();
    void openEditor() noexcept { editorRequested.store(true, std::memory_order_release); }
    std::string getEditorURL();
    std::string getError();

    Queue<Request, 128> requests;
    Queue<Audio, 128> results;
    std::atomic<uint64_t> generation{};
    std::atomic<uint64_t> restored{};
    std::atomic<bool> online{};
    std::atomic<bool> audition{};
    std::atomic<float> peak{};
    std::atomic<bool> visualizerVisible{true};
    std::atomic<bool> editorOpen{};
    std::atomic<uint32_t> scopeRate{};
    std::array<std::atomic<float>, 2 * scopeCapacity> scope{};
    std::atomic<uint64_t> scopeEnd{};
    std::array<std::atomic<float>, layerLimit> meters{};
    std::atomic<int> journeyIndex{-1};
    std::atomic<unsigned> lateBlocks{};
    std::array<std::atomic<float>, controlCount> controlDefaults{};

private:
    void run();
    void error(std::string message);
    std::mutex lock;
    std::string program{"{}"};
    std::string projectAssets;
    std::string editorURL;
    std::string lastError;
    uint64_t revision{1};
    uint64_t hostRevision{};
    std::atomic<bool> stopping{};
    std::atomic<bool> editorRequested{};
    std::thread thread;
};

std::string resourceDirectory();
}
