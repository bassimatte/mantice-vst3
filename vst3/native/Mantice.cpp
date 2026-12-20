#include "Mantice.hpp"

#include "base/source/fstreamer.h"
#include "base/source/fstring.h"
#include "pluginterfaces/vst/ivstevents.h"
#include "pluginterfaces/vst/ivstparameterchanges.h"
#include "pluginterfaces/vst/ivstprocesscontext.h"
#include "public.sdk/source/main/pluginfactory.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <type_traits>

using namespace Steinberg;
using namespace Steinberg::Vst;

namespace Mantice {
static const FUID uid(0x600FAB18, 0x7B554F05, 0xA40F3EDF, 0x2F5872CE);
static constexpr uint32_t stateVersion = 3;

namespace {
class SoundParameter final : public RangeParameter {
public:
    SoundParameter(const String& name, ParamID id, const Control& settings)
        : RangeParameter(name.text16(), id, String(settings.unit).text16(), settings.min, settings.max, settings.initial),
          control(settings) {
        getInfo().defaultNormalizedValue = control.normalized(control.initial);
        setNormalized(getInfo().defaultNormalizedValue);
        setPrecision(control.max <= 1.0 ? 3 : 2);
    }

    ParamValue toPlain(ParamValue value) const override { return control.plain(value); }
    ParamValue toNormalized(ParamValue value) const override {
        return control.normalized(std::clamp(value, control.min, control.max));
    }

private:
    const Control& control;
};
}

FUnknown* Plugin::create(void*) {
    return static_cast<IAudioProcessor*>(new Plugin);
}

tresult PLUGIN_API Plugin::queryInterface(const TUID iid, void** object) {
    if (!object)
        return kInvalidArgument;
    if (FUnknownPrivate::iidEqual(iid, IPrefetchableSupport::iid)) {
        *object = static_cast<IPrefetchableSupport*>(this);
        addRef();
        return kResultOk;
    }
    return SingleComponentEffect::queryInterface(iid, object);
}

tresult PLUGIN_API Plugin::getPrefetchableSupport(PrefetchableSupport& support) {
    // The audio queue is bounded for real-time operation. Hosts use the
    // synchronous drain path when bouncing in kOffline.
    support = kIsNeverPrefetchable;
    return kResultOk;
}

tresult PLUGIN_API Plugin::initialize(FUnknown* context) {
    auto result = SingleComponentEffect::initialize(context);
    if (result != kResultOk)
        return result;
    addAudioOutput(STR16("Stereo Out"), SpeakerArr::kStereo);
    addEventInput(STR16("MIDI In"), 16);
    processContextRequirements.needTransportState();

    parameters.addParameter(new RangeParameter(STR16("Plug-in Output"), gainId, STR16("dB"),
                                                -36.0, 12.0, 0.0));
    auto* playback = new StringListParameter(STR16("Playback"), modeId);
    playback->appendString(STR16("Transport"));
    playback->appendString(STR16("MIDI"));
    playback->appendString(STR16("Free Run"));
    parameters.addParameter(playback);
    parameters.addParameter(STR16("Bypass"), nullptr, 1, 0.0,
                            ParameterInfo::kCanAutomate | ParameterInfo::kIsBypass, bypassId);
    for (std::size_t index = 0; index < controlCount; ++index) {
        const auto& control = controlDescription(index);
        const auto id = controlId(index);
        String title;
        if (id >= layerParamBase)
            title.printf("Layer %u ", (id - layerParamBase) / layerParamStride + 1);
        title.append(control.title);
        parameters.addParameter(new SoundParameter(title, id, control));
        bridge.controlDefaults[index].store(static_cast<float>(control.normalized(control.initial)), std::memory_order_relaxed);
        controlOverrides[index].store(noOverride, std::memory_order_relaxed);
    }
    try {
        bridge.start();
    } catch (...) {
        SingleComponentEffect::terminate();
        return kResultFalse;
    }
    return kResultOk;
}

tresult PLUGIN_API Plugin::terminate() {
    bridge.stop();
    return SingleComponentEffect::terminate();
}

tresult PLUGIN_API Plugin::setupProcessing(ProcessSetup& setup) {
    if (!std::isfinite(setup.sampleRate) || setup.sampleRate < 8000 || setup.sampleRate > 384000)
        return kResultFalse;
    reset();
    return SingleComponentEffect::setupProcessing(setup);
}

tresult PLUGIN_API Plugin::setProcessing(TBool state) {
    if (state)
        restartRequested.store(true, std::memory_order_release);
    return kResultOk;
}

tresult PLUGIN_API Plugin::setBusArrangements(SpeakerArrangement*, int32 ins,
                                             SpeakerArrangement* outs, int32 outputCount) {
    return ins == 0 && outputCount == 1 && outs && outs[0] == SpeakerArr::kStereo
        ? kResultTrue : kResultFalse;
}

tresult PLUGIN_API Plugin::canProcessSampleSize(int32 size) {
    return size == kSample32 || size == kSample64 ? kResultTrue : kResultFalse;
}

double Plugin::parameter(ParamID id) const noexcept {
    switch (id) {
        case gainId: return gain.load(std::memory_order_relaxed);
        case modeId: return mode.load(std::memory_order_relaxed);
        case bypassId: return bypass.load(std::memory_order_relaxed);
        default:
            if (const auto index = controlIndex(id); index >= 0) {
                const auto value = controlOverride(index);
                return value < 0.f ? bridge.controlDefaults[index].load(std::memory_order_relaxed) : value;
            }
            return 0.0;
    }
}

void Plugin::updateParameter(ParamID id, double value) noexcept {
    if (!std::isfinite(value))
        return;
    value = std::clamp(value, 0.0, 1.0);
    switch (id) {
        case gainId: gain.store(value, std::memory_order_relaxed); break;
        case modeId: mode.store(value, std::memory_order_relaxed); break;
        case bypassId: bypass.store(value, std::memory_order_relaxed); break;
        default:
            if (const auto index = controlIndex(id); index >= 0)
                controlOverrides[index].store(static_cast<float>(value), std::memory_order_relaxed);
    }
}

tresult PLUGIN_API Plugin::setParamNormalized(ParamID id, ParamValue value) {
    auto result = SingleComponentEffect::setParamNormalized(id, value);
    if (result == kResultOk)
        updateParameter(id, value);
    return result;
}

ParamValue PLUGIN_API Plugin::getParamNormalized(ParamID id) {
    return controlIndex(id) >= 0 ? parameter(id) : SingleComponentEffect::getParamNormalized(id);
}

void Plugin::editorChange(ParamID id, double value) {
    const auto index = controlIndex(id);
    if (index < 0 && id != gainId && id != modeId && id != bypassId)
        return;
    beginEdit(id);
    if (index < 0 || controlOverride(index) >= 0.f)
        setParamNormalized(id, value);
    else
        bridge.controlDefaults[index].store(static_cast<float>(value), std::memory_order_relaxed);
    performEdit(id, value);
    endEdit(id);
}

tresult PLUGIN_API Plugin::getState(IBStream* stream) {
    if (!stream)
        return kInvalidArgument;
    auto program = bridge.getProgram();
    ControlValues overrides;
    for (std::size_t index = 0; index < overrides.size(); ++index)
        overrides[index] = controlOverride(index);
    IBStreamer writer(stream, kLittleEndian);
    if (!writer.writeInt32u(stateVersion)
        || !writer.writeDouble(parameter(gainId))
        || !writer.writeDouble(parameter(modeId))
        || !writer.writeDouble(parameter(bypassId))
        || !writer.writeInt8u(bridge.visualizerVisible.load(std::memory_order_relaxed))
        || !writer.writeInt32u(static_cast<uint32>(std::count_if(overrides.begin(), overrides.end(),
                                                               [](float value) { return value >= 0.f; }))))
        return kResultFalse;
    for (std::size_t index = 0; index < overrides.size(); ++index) {
        if (overrides[index] >= 0.f && (!writer.writeInt32u(controlId(index)) || !writer.writeFloat(overrides[index])))
            return kResultFalse;
    }
    if (!writer.writeInt32u(static_cast<uint32>(program.size()))
        || writer.writeRaw(program.data(), static_cast<TSize>(program.size())) != static_cast<TSize>(program.size()))
        return kResultFalse;
    return kResultOk;
}

tresult PLUGIN_API Plugin::setState(IBStream* stream) {
    if (!stream)
        return kInvalidArgument;
    IBStreamer reader(stream, kLittleEndian);
    uint32 version{}, size{};
    double outputLevel{}, playback{}, muted{};
    uint8 visualizerVisible = 1;
    if (!reader.readInt32u(version) || version < 1 || version > stateVersion
        || !reader.readDouble(outputLevel) || !reader.readDouble(playback) || !reader.readDouble(muted)
        || !std::isfinite(outputLevel) || !std::isfinite(playback) || !std::isfinite(muted)
        || (version >= 2 && !reader.readInt8u(visualizerVisible)))
        return kResultFalse;
    ControlValues overrides;
    overrides.fill(noOverride);
    if (version >= 3) {
        uint32 count{};
        if (!reader.readInt32u(count) || count > controlCount)
            return kResultFalse;
        for (uint32 i = 0; i < count; ++i) {
            uint32 id{};
            float value{};
            if (!reader.readInt32u(id) || !reader.readFloat(value) || !std::isfinite(value) || value < 0.f || value > 1.f)
                return kResultFalse;
            if (const auto index = controlIndex(id); index >= 0)
                overrides[index] = value;
        }
    }
    if (!reader.readInt32u(size) || size < 2 || size > stateLimit)
        return kResultFalse;
    std::string program(size, '\0');
    if (reader.readRaw(program.data(), size) != size || program.front() != '{' || program.back() != '}')
        return kResultFalse;
    setParamNormalized(gainId, std::clamp(outputLevel, 0.0, 1.0));
    setParamNormalized(modeId, std::clamp(playback, 0.0, 1.0));
    setParamNormalized(bypassId, std::clamp(muted, 0.0, 1.0));
    for (std::size_t index = 0; index < overrides.size(); ++index)
        controlOverrides[index].store(overrides[index], std::memory_order_relaxed);
    bridge.audition.store(false, std::memory_order_relaxed);
    bridge.visualizerVisible.store(visualizerVisible != 0, std::memory_order_relaxed);
    bridge.setProgram(std::move(program), true);
    restartRequested.store(true, std::memory_order_release);
    return kResultOk;
}

tresult PLUGIN_API Plugin::setComponentState(IBStream*) {
    // The audio component and controller are the same instance.
    return kResultOk;
}

void Plugin::event(const Event& eventData) noexcept {
    const bool on = eventData.type == Event::kNoteOnEvent && eventData.noteOn.velocity > 0;
    if (!on && eventData.type != Event::kNoteOnEvent && eventData.type != Event::kNoteOffEvent)
        return;
    const auto id = on || eventData.type == Event::kNoteOnEvent ? eventData.noteOn.noteId : eventData.noteOff.noteId;
    const auto pitch = eventData.type == Event::kNoteOnEvent ? eventData.noteOn.pitch : eventData.noteOff.pitch;
    const auto channel = eventData.type == Event::kNoteOnEvent ? eventData.noteOn.channel : eventData.noteOff.channel;
    if (pitch < 0 || pitch > 127)
        return;
    auto match = std::find_if(notes.begin(), notes.end(), [=](const Note& note) {
        return note.stamp && channel == note.channel && (id >= 0 ? note.id == id : note.pitch == pitch);
    });
    if (on) {
        if (match == notes.end())
            match = std::min_element(notes.begin(), notes.end(), [](const Note& a, const Note& b) { return a.stamp < b.stamp; });
        *match = Note{id, pitch, channel, ++noteStamp, eventData.noteOn.velocity};
    } else if (match != notes.end()) {
        *match = Note{};
    }
    held = *std::max_element(notes.begin(), notes.end(), [](const Note& a, const Note& b) { return a.stamp < b.stamp; });
}

void Plugin::reset() noexcept {
    clock = 0;
    generation = bridge.generation.fetch_add(1, std::memory_order_acq_rel) + 1;
    envelopeDelay.fill(0);
    requested.fill(false);
    notes.fill(Note{});
    held = Note{};
    noteStamp = 0;
    envelope = recoveryGain = 0;
    smoothedGain = static_cast<float>(std::pow(10.0, (parameter(gainId) * 48.0 - 36.0) / 20.0));
    scopePosition = 0;
    bridge.scopeEnd.store(0, std::memory_order_release);
    wasWanted = blockActive = blockRestart = hasOutput = false;
    blockTranspose = 0;
}

void Plugin::takeOutput(uint64_t position, bool offline) noexcept {
    using namespace std::chrono_literals;
    hasOutput = false;
    const auto deadline = offline ? std::chrono::steady_clock::now() + 30s
                                  : std::chrono::steady_clock::time_point{};
    do {
        while (const auto* block = bridge.results.front()) {
            if (block->generation == generation && block->position > position)
                return;
            if (block->generation == generation && block->position == position) {
                output = *block;
                bridge.results.pop();
                hasOutput = true;
                return;
            }
            bridge.results.pop();
        }
        if (!offline)
            break;
        if (!bridge.online.load(std::memory_order_acquire) && !bridge.getError().empty())
            break;
        std::this_thread::sleep_for(1ms);
    } while (std::chrono::steady_clock::now() < deadline);
    bridge.lateBlocks.fetch_add(1, std::memory_order_relaxed);
}

namespace {
struct AutomationCursor {
    IParamValueQueue* queue{};
    int32 index{}, offset{};
    ParamValue value{};

    void advance() {
        if (!queue || index >= queue->getPointCount() || queue->getPoint(index++, offset, value) != kResultTrue)
            offset = INT32_MAX;
    }
};

struct SoundAutomation {
    ParamID id{};
    AutomationCursor cursor;
    int32 previousOffset{-1};
    ParamValue previousValue{};
};
}

template<class Sample>
tresult Plugin::render(ProcessData& data) noexcept {
    const bool offline = data.processMode == kOffline;
    const bool hostPlaying = !data.processContext || (data.processContext->state & ProcessContext::kPlaying);
    const bool audition = !offline && bridge.audition.load(std::memory_order_acquire);
    const int32 count = std::max<int32>(data.numSamples, 0);
    const uint32_t rate = static_cast<uint32_t>(std::llround(processSetup.sampleRate));
    const bool captureScope = !offline && bridge.editorOpen.load(std::memory_order_relaxed)
        && bridge.visualizerVisible.load(std::memory_order_relaxed);
    if (!captureScope)
        scopePosition = 0;
    const auto fade = 1.f / std::max(1.f, static_cast<float>(rate) * 0.012f);
    const auto smooth = 1.f - std::exp(-1.f / (static_cast<float>(rate) * 0.004f));
    Sample* left = nullptr;
    Sample* right = nullptr;
    if (data.numOutputs && data.outputs && data.outputs[0].numChannels == 2) {
        auto buffers = [&]() {
            if constexpr (std::is_same_v<Sample, Sample32>)
                return data.outputs[0].channelBuffers32;
            else
                return data.outputs[0].channelBuffers64;
        }();
        if (buffers) {
            left = buffers[0];
            right = buffers[1];
        }
    }

    std::array<AutomationCursor, 3> changes{};
    std::array<SoundAutomation, controlCount> soundChanges;
    std::size_t soundChangeCount{};
    constexpr std::array<ParamID, 3> ids{gainId, modeId, bypassId};
    if (auto* inputs = data.inputParameterChanges) {
        for (int32 i = 0; i < inputs->getParameterCount(); ++i) {
            auto* queue = inputs->getParameterData(i);
            if (!queue)
                continue;
            const auto id = queue->getParameterId();
            if (controlIndex(id) >= 0 && queue->getPointCount() > 0) {
                if (soundChangeCount < soundChanges.size()) {
                    auto& change = soundChanges[soundChangeCount++];
                    change = {id, {queue}, -1, parameter(id)};
                    change.cursor.advance();
                }
                continue;
            }
            for (std::size_t j = 0; j < ids.size(); ++j) {
                if (queue->getParameterId() == ids[j]) {
                    changes[j].queue = queue;
                    changes[j].advance();
                }
            }
        }
    }

    auto applySoundChanges = [&](int32 sample) {
        for (std::size_t j = 0; j < soundChangeCount; ++j) {
            auto& change = soundChanges[j];
            auto& cursor = change.cursor;
            while (cursor.offset <= sample) {
                change.previousOffset = cursor.offset;
                change.previousValue = cursor.value;
                cursor.advance();
            }
            auto value = change.previousValue;
            if (cursor.offset != INT32_MAX && cursor.offset > change.previousOffset) {
                const auto fraction = static_cast<double>(sample - change.previousOffset) / (cursor.offset - change.previousOffset);
                value += fraction * (cursor.value - value);
            }
            updateParameter(change.id, value);
        }
    };

    Event next{};
    int32 eventIndex = 0;
    auto nextEvent = [&]() {
        return data.inputEvents && eventIndex < data.inputEvents->getEventCount()
            && data.inputEvents->getEvent(eventIndex++, next) == kResultOk;
    };
    bool haveEvent = nextEvent();
    float blockPeak = 0.0f;
    float gainValue = static_cast<float>(std::pow(10.0, (parameter(gainId) * 48.0 - 36.0) / 20.0));
    for (int32 i = 0; i < count; ++i, ++clock) {
        for (std::size_t j = 0; j < changes.size(); ++j) {
            while (changes[j].queue && changes[j].offset <= i) {
                updateParameter(ids[j], changes[j].value);
                if (ids[j] == gainId)
                    gainValue = static_cast<float>(std::pow(10.0, (parameter(gainId) * 48.0 - 36.0) / 20.0));
                changes[j].advance();
            }
        }
        while (haveEvent && next.sampleOffset <= i) {
            event(next);
            haveEvent = nextEvent();
        }

        const auto trigger = static_cast<Mode>(std::lround(parameter(modeId) * 2.0));
        const bool wanted = audition || trigger == Mode::Free
            || (trigger == Mode::Transport && hostPlaying)
            || (trigger == Mode::Midi && held.stamp != 0);
        const bool muted = parameter(bypassId) >= 0.5;
        const float target = wanted && !muted
            ? (trigger == Mode::Midi && !audition ? std::clamp(held.velocity, 0.f, 1.f) : 1.f) : 0.f;
        const auto frame = static_cast<unsigned>(clock % quantum);
        if (wanted && !wasWanted)
            blockRestart = true;
        if (wanted && trigger == Mode::Midi && held.stamp && !audition)
            blockTranspose = static_cast<int32_t>(held.pitch) - 60;
        wasWanted = wanted;
        envelope += std::clamp(target - envelope, -fade, fade);
        blockActive = blockActive || wanted || envelope > 0;

        const auto delaySlot = clock % latency;
        const auto delayed = envelopeDelay[delaySlot];
        smoothedGain += smooth * (gainValue - smoothedGain);
        envelopeDelay[delaySlot] = envelope * smoothedGain;

        if (frame == 0) {
            hasOutput = false;
            if (clock >= latency) {
                const auto position = clock - latency;
                if (requested[(position / quantum) % requested.size()])
                    takeOutput(position, offline);
            }
        }
        float l = 0, r = 0;
        if (hasOutput) {
            recoveryGain = std::min(1.0f, recoveryGain + fade * 3);
            l = output.samples[2 * frame] * delayed * recoveryGain;
            r = output.samples[2 * frame + 1] * delayed * recoveryGain;
        } else {
            recoveryGain = 0;
        }
        if (left)
            left[i] = static_cast<Sample>(l);
        if (right)
            right[i] = static_cast<Sample>(r);
        blockPeak = std::max({blockPeak, std::abs(l), std::abs(r)});
        if (captureScope) {
            const auto slot = 2 * (scopePosition++ % scopeCapacity);
            bridge.scope[slot].store(l, std::memory_order_relaxed);
            bridge.scope[slot + 1].store(r, std::memory_order_relaxed);
        }

        if (soundChangeCount && (frame == quantum - 1 || i == count - 1))
            applySoundChanges(i);
        if (frame == quantum - 1) {
            const auto time = clock - frame;
            const auto position = (time / quantum) % requested.size();
            requested[position] = false;
            if (blockActive) {
                Request request{generation, time, rate, blockTranspose, blockRestart ? 1U : 0U};
                for (std::size_t index = 0; index < request.controls.size(); ++index)
                    request.controls[index] = controlOverride(index);
                requested[position] = bridge.requests.push(request);
            }
            blockActive = blockRestart = false;
            if (trigger != Mode::Midi)
                blockTranspose = 0;
        }
    }

    // Hosts can deliver changes without supplying any audio buffers.
    if (!count)
        applySoundChanges(INT32_MAX - 1);
    for (std::size_t j = 0; j < changes.size(); ++j) {
        auto* queue = changes[j].queue;
        if (queue && queue->getPointCount() && !count) {
            int32 offset{};
            ParamValue value{};
            if (queue->getPoint(queue->getPointCount() - 1, offset, value) == kResultTrue)
                updateParameter(ids[j], value);
        }
    }
    if (data.numOutputs && data.outputs)
        data.outputs[0].silenceFlags = blockPeak > 0 ? 0 : 3;
    bridge.peak.store(blockPeak, std::memory_order_relaxed);
    bridge.scopeRate.store(rate, std::memory_order_relaxed);
    bridge.scopeEnd.store(scopePosition, std::memory_order_release);
    return kResultOk;
}

tresult PLUGIN_API Plugin::process(ProcessData& data) {
    if (restartRequested.exchange(false, std::memory_order_acq_rel))
        reset();
    return data.symbolicSampleSize == kSample64 ? render<Sample64>(data) : render<Sample32>(data);
}
}

BEGIN_FACTORY_DEF("Matteo Bassi", "https://github.com/bassimatte/mantice", "")
DEF_CLASS2(INLINE_UID_FROM_FUID(Mantice::uid), PClassInfo::kManyInstances,
           kVstAudioEffectClass, "MANTICE", 0, "Instrument|Synth",
           "1.2.0", kVstVersionString, Mantice::Plugin::create)
END_FACTORY
