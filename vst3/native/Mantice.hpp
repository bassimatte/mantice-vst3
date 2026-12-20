#pragma once

#include "Bridge.hpp"
#include "public.sdk/source/vst/vstsinglecomponenteffect.h"
#include "pluginterfaces/vst/ivstevents.h"
#include "pluginterfaces/vst/ivstprefetchablesupport.h"

namespace Mantice {
enum Parameter : Steinberg::Vst::ParamID { gainId = 100, modeId = 101, bypassId = 102 };
enum class Mode { Transport, Midi, Free };

class Plugin final : public Steinberg::Vst::SingleComponentEffect, public Steinberg::Vst::IPrefetchableSupport {
public:
    static Steinberg::FUnknown* create(void*);
    REFCOUNT_METHODS(SingleComponentEffect)
    Steinberg::tresult PLUGIN_API queryInterface(const Steinberg::TUID iid, void** object) override;
    Steinberg::tresult PLUGIN_API getPrefetchableSupport(Steinberg::Vst::PrefetchableSupport& support) override;

    Steinberg::tresult PLUGIN_API initialize(Steinberg::FUnknown* context) override;
    Steinberg::tresult PLUGIN_API terminate() override;
    Steinberg::tresult PLUGIN_API setupProcessing(Steinberg::Vst::ProcessSetup& setup) override;
    Steinberg::tresult PLUGIN_API setProcessing(Steinberg::TBool state) override;
    Steinberg::tresult PLUGIN_API setBusArrangements(Steinberg::Vst::SpeakerArrangement*, Steinberg::int32,
                                                    Steinberg::Vst::SpeakerArrangement*, Steinberg::int32) override;
    Steinberg::tresult PLUGIN_API canProcessSampleSize(Steinberg::int32 size) override;
    Steinberg::uint32 PLUGIN_API getLatencySamples() override { return latency; }
    Steinberg::uint32 PLUGIN_API getTailSamples() override { return Steinberg::Vst::kInfiniteTail; }
    Steinberg::tresult PLUGIN_API process(Steinberg::Vst::ProcessData& data) override;

    Steinberg::tresult PLUGIN_API getState(Steinberg::IBStream* stream) override;
    Steinberg::tresult PLUGIN_API setState(Steinberg::IBStream* stream) override;
    Steinberg::tresult PLUGIN_API setComponentState(Steinberg::IBStream*) override;
    Steinberg::Vst::ParamValue PLUGIN_API getParamNormalized(Steinberg::Vst::ParamID) override;
    Steinberg::tresult PLUGIN_API setParamNormalized(Steinberg::Vst::ParamID, Steinberg::Vst::ParamValue) override;
    Steinberg::IPlugView* PLUGIN_API createView(Steinberg::FIDString name) override;

    void editorChange(Steinberg::Vst::ParamID id, double value);
    double parameter(Steinberg::Vst::ParamID id) const noexcept;
    float controlOverride(std::size_t index) const noexcept { return controlOverrides[index].load(std::memory_order_relaxed); }
    void restartAudition() noexcept { restartRequested.store(true, std::memory_order_release); }
    Bridge bridge;

private:
    struct Note {
        Steinberg::int32 id{-1};
        Steinberg::int16 pitch{}, channel{};
        uint64_t stamp{};
        float velocity{};
    };
    void event(const Steinberg::Vst::Event& event) noexcept;
    void reset() noexcept;
    void updateParameter(Steinberg::Vst::ParamID id, double value) noexcept;
    void takeOutput(uint64_t position, bool offline) noexcept;
    template<class Sample> Steinberg::tresult render(Steinberg::Vst::ProcessData& data) noexcept;

    std::array<Note, 128> notes{};
    Note held{};
    uint64_t noteStamp{};
    std::atomic<double> gain{0.75}, mode{0.0}, bypass{0.0};
    std::array<std::atomic<float>, controlCount> controlOverrides{};
    std::atomic<bool> restartRequested{true};
    uint64_t clock{}, generation{}, scopePosition{};
    std::array<float, latency> envelopeDelay{};
    std::array<bool, latency / quantum + 1> requested{};
    Audio output{};
    float envelope{}, recoveryGain{}, smoothedGain{};
    bool wasWanted{}, blockActive{}, blockRestart{}, hasOutput{};
    int32_t blockTranspose{};
};
}
