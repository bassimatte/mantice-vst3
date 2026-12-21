#import <AppKit/AppKit.h>
#import <WebKit/WebKit.h>

#include "../native/Automation.hpp"
#include "base/source/fobject.h"
#include "base/source/fstreamer.h"
#include "pluginterfaces/gui/iplugview.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "pluginterfaces/vst/ivstprocesscontext.h"
#include "public.sdk/source/common/memorystream.h"
#include "public.sdk/source/vst/hosting/eventlist.h"
#include "public.sdk/source/vst/hosting/hostclasses.h"
#include "public.sdk/source/vst/hosting/module.h"
#include "public.sdk/source/vst/hosting/parameterchanges.h"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <thread>
#include <vector>

using namespace Steinberg;
using namespace Steinberg::Vst;
using namespace std::chrono_literals;

namespace {
constexpr ParamID layer1Cutoff = Mantice::layerParamBase + 1;
constexpr ParamID layer2Volume = Mantice::layerParamBase + Mantice::layerParamStride;

void require(bool condition, const char* message) {
    if (!condition)
        throw std::runtime_error(message);
}

struct Host {
    explicit Host(const std::string& path) {
        std::string error;
        module = VST3::Hosting::Module::create(path, error);
        if (!module)
            throw std::runtime_error(error);
        const auto& factory = module->getFactory();
        const auto classes = factory.classInfos();
        require(classes.size() == 1, "Expected one plug-in class");
        component = factory.createInstance<IComponent>(classes.front().ID());
        require(component && component->initialize(&application) == kResultOk, "Component failed to initialize");
        require(component->queryInterface(IAudioProcessor::iid, reinterpret_cast<void**>(&processor)) == kResultOk,
                "Audio processor unavailable");
        require(component->queryInterface(IEditController::iid, reinterpret_cast<void**>(&controller)) == kResultOk,
                "Editor controller unavailable");
        require(component->getBusCount(kAudio, kInput) == 0 && component->getBusCount(kAudio, kOutput) == 1
                && component->getBusCount(kEvent, kInput) == 1, "Incorrect audio or event busses");
        require(controller->getParameterCount() == 3 + Mantice::controlCount, "Incorrect number of plug-in parameters");
        SpeakerArrangement format = SpeakerArr::kStereo;
        require(processor->setBusArrangements(nullptr, 0, &format, 1) == kResultTrue, "Stereo bus rejected");
    }

    ~Host() {
        end();
        if (processor) processor->release();
        if (controller) controller->release();
        if (component) component->terminate();
    }

    void begin(int rate, int32 type, int32 mode) {
        end();
        ProcessSetup setup{mode, type, 768, static_cast<double>(rate)};
        require(processor->setupProcessing(setup) == kResultOk, "Setup failed");
        require(component->activateBus(kAudio, kOutput, 0, true) == kResultOk, "Bus activation failed");
        require(component->setActive(true) == kResultOk, "Component activation failed");
        require(processor->setProcessing(true) == kResultOk, "Could not start processing");
        active = true;
    }

    void end() {
        if (active) {
            processor->setProcessing(false);
            component->setActive(false);
            active = false;
        }
    }

    VST3::Hosting::Module::Ptr module;
    HostApplication application;
    IPtr<IComponent> component;
    IAudioProcessor* processor{};
    IEditController* controller{};
    bool active{};
};

struct Capture {
    std::vector<double> left, right;
    double peak(std::size_t start, std::size_t end) const {
        double result = 0;
        for (auto i = start; i < end; ++i)
            result = std::max({result, std::abs(left[i]), std::abs(right[i])});
        return result;
    }
};

template<typename Sample>
Capture render(Host& host, int rate, std::size_t frames, int processMode,
               bool transport, bool midi = false, bool bypass = false, bool cutoffSweep = false) {
    constexpr bool single = std::is_same_v<Sample, float>;
    const auto symbol = single ? kSample32 : kSample64;
    host.begin(rate, symbol, processMode);
    ProcessContext context{};
    context.state = transport ? ProcessContext::kPlaying : 0;
    context.sampleRate = rate;
    Capture result;
    EventList events(4);
    ParameterChanges automation(3);
    std::array<Sample, 768> l{}, r{};
    Sample* buffers[]{l.data(), r.data()};
    AudioBusBuffers output{};
    output.numChannels = 2;
    if constexpr (single)
        output.channelBuffers32 = buffers;
    else
        output.channelBuffers64 = buffers;
    ProcessData data;
    data.processMode = processMode;
    data.symbolicSampleSize = symbol;
    data.numOutputs = 1;
    data.outputs = &output;
    data.processContext = &context;
    data.inputEvents = &events;
    data.inputParameterChanges = &automation;
    constexpr int sizes[]{153, 64, 768, 39, 512, 217};
    const auto start = std::chrono::steady_clock::now();
    for (std::size_t i = 0, block = 0; i < frames; ++block) {
        data.numSamples = std::min<int32>(sizes[block % std::size(sizes)], static_cast<int32>(frames - i));
        context.projectTimeSamples = static_cast<TSamples>(i);
        events.clear();
        automation.clearQueue();
        auto inBlock = [&](std::size_t offset) { return offset >= i && offset < i + data.numSamples; };
        if (midi && inBlock(39)) {
            Event note{};
            note.type = Event::kNoteOnEvent;
            note.sampleOffset = 39 - static_cast<int32>(i);
            note.noteOn = {0, 60, 0.f, 1.f, 0, 4};
            require(events.addEvent(note) == kResultOk, "Cannot queue note-on");
        }
        if (midi && inBlock(2501)) {
            Event note{};
            note.type = Event::kNoteOffEvent;
            note.sampleOffset = 2501 - static_cast<int32>(i);
            note.noteOff = {0, 60, 0.0f, 4, 0.0f};
            require(events.addEvent(note) == kResultOk, "Cannot queue note-off");
        }
        if (bypass && inBlock(1903)) {
            int32 index{};
            const ParamID bypassId = 102;
            automation.addParameterData(bypassId, index)->addPoint(1903 - static_cast<int32>(i), 1.0, index);
        }
        if (cutoffSweep && inBlock(8000)) {
            int32 index{};
            automation.addParameterData(layer1Cutoff, index)->addPoint(8000 - static_cast<int32>(i), 1.0, index);
        }
        require(host.processor->process(data) == kResultOk, "Audio process failed");
        for (int32 n = 0; n < data.numSamples; ++n) {
            require(std::isfinite(l[n]) && std::isfinite(r[n]), "Non-finite audio output");
            result.left.push_back(l[n]);
            result.right.push_back(r[n]);
        }
        i += data.numSamples;
        if (processMode == kRealtime)
            std::this_thread::sleep_until(start + std::chrono::duration<double>(double(i) / rate));
    }
    host.end();
    return result;
}

struct HostEdits : FObject, IComponentHandler {
    ParamID edited{Steinberg::Vst::kNoParamId};
    ParamValue value{};
    bool began{}, ended{};

    REFCOUNT_METHODS(FObject)
    DEFINE_INTERFACES
    DEF_INTERFACE(IComponentHandler)
    END_DEFINE_INTERFACES(FObject)

    tresult PLUGIN_API beginEdit(ParamID id) override {
        if (id == layer1Cutoff) began = true;
        return kResultOk;
    }
    tresult PLUGIN_API performEdit(ParamID id, ParamValue newValue) override {
        if (id == layer1Cutoff) {
            edited = id;
            value = newValue;
        }
        return kResultOk;
    }
    tresult PLUGIN_API endEdit(ParamID id) override {
        if (id == layer1Cutoff) ended = true;
        return kResultOk;
    }
    tresult PLUGIN_API restartComponent(int32) override { return kResultOk; }
};

void testHostControls(const std::string& path) {
    Host host(path);
    auto* controller = host.controller;
    bool cutoffAvailable = false;
    for (int32 index = 0; index < controller->getParameterCount(); ++index) {
        ParameterInfo info{};
        require(controller->getParameterInfo(index, info) == kResultOk, "Host could not read VST3 parameter metadata");
        if (info.id == layer1Cutoff)
            cutoffAvailable = (info.flags & ParameterInfo::kCanAutomate) && info.stepCount == 0;
    }
    require(cutoffAvailable && controller->normalizedParamToPlain(layer1Cutoff, 0) == 20,
            "The host cannot automate the layer filter cutoff");

    const std::string patch = R"({"params":{"name":"Test sweep","layers":[{"name":"Sweep","type":"subtractive","root":440,"voices":1,"waveform":"saw","amp_min":0.18,"amp_max":0.2,"sub_mix":0,"filter_type":"lp","filter_cutoff":20},{"name":"Second layer","type":"subtractive","root":660,"voices":1,"amp_min":0.1,"amp_max":0.15,"filter_type":"off"}]}})";
    MemoryStream previous;
    IBStreamer writer(&previous, kLittleEndian);
    require(writer.writeInt32u(2) && writer.writeDouble(0.75) && writer.writeDouble(0) && writer.writeDouble(0)
            && writer.writeInt8u(1) && writer.writeInt32u(static_cast<uint32>(patch.size()))
            && writer.writeRaw(patch.data(), static_cast<TSize>(patch.size())) == static_cast<TSize>(patch.size()),
            "Could not create an old project fixture for the host filter test");
    previous.seek(0, IBStream::kIBSeekSet, nullptr);
    require(host.component->setState(&previous) == kResultOk, "Could not recall a v2 patch");
    controller->setParamNormalized(layer2Volume, 0.0);
    controller->setParamNormalized(layer1Cutoff, 0.0);
    const auto closed = render<float>(host, 48000, 30000, kOffline, true);
    const auto sweep = render<float>(host, 48000, 30000, kOffline, true, false, false, true);
    require(sweep.peak(7000, 10000) < 0.01 && sweep.peak(20000, 29000) > 0.04
            && sweep.peak(20000, 29000) > 5 * closed.peak(20000, 29000),
            "Cutoff automation did not open the actual layer filter");

    MemoryStream saved;
    require(host.component->getState(&saved) == kResultOk, "Could not save host controls");
    saved.seek(0, IBStream::kIBSeekSet, nullptr);
    Host reopened(path);
    require(reopened.component->setState(&saved) == kResultOk
            && reopened.controller->getParamNormalized(layer1Cutoff) == 1
            && reopened.controller->getParamNormalized(layer2Volume) == 0, "Host settings did not survive project recall");
    std::cout << "Host automation verified cutoff, layer addressing, and project recall\n";
}

WKWebView* findWebView(NSView* parent) {
    if ([parent isKindOfClass:WKWebView.class])
        return (WKWebView*)parent;
    for (NSView* child in parent.subviews) {
        if (auto* view = findWebView(child))
            return view;
    }
    return nil;
}

void tick() {
    [[NSRunLoop mainRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.025]];
}

id evaluate(WKWebView* web, NSString* expression) {
    __block id result;
    __block BOOL done = NO;
    [web evaluateJavaScript:expression completionHandler:^(id value, NSError* error) {
        result = value ?: (id)error;
        done = YES;
    }];
    for (auto limit = std::chrono::steady_clock::now() + 2s; !done && std::chrono::steady_clock::now() < limit;)
        tick();
    return result;
}

bool waitForEditor(WKWebView* web, NSString* expression) {
    const auto deadline = std::chrono::steady_clock::now() + 5s;
    while (std::chrono::steady_clock::now() < deadline) {
        id result = evaluate(web, expression);
        if ([result isKindOfClass:NSNumber.class] && [result boolValue])
            return true;
        tick();
    }
    return false;
}

void testEditor(Host& host, bool refreshCommunity) {
    [NSApplication sharedApplication];
    auto edits = owned(new HostEdits);
    require(host.controller->setComponentHandler(edits) == kResultOk, "The editor did not accept host edit callbacks");
    auto* window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 1160, 760)
                                              styleMask:NSWindowStyleMaskTitled
                                                backing:NSBackingStoreBuffered defer:NO];
    window.title = @"MANTICE editor smoke test";
    auto view = owned(host.controller->createView(ViewType::kEditor));
    require(view && view->isPlatformTypeSupported(kPlatformTypeNSView) == kResultTrue, "No Cocoa plug-in editor");
    require(view->attached((__bridge void*)window.contentView, kPlatformTypeNSView) == kResultOk, "Editor attachment failed");
    auto* web = findWebView(window.contentView);
    require(web != nil, "No embedded WebKit editor");
    bool ready = false;
    NSString* description;
    const auto timeout = std::chrono::steady_clock::now() + 20s;
    while (!ready && std::chrono::steady_clock::now() < timeout) {
        id state = evaluate(web, @"typeof currentParams === 'undefined' ? location.href : [currentParams?.name, document.querySelectorAll('.preset-item').length, document.getElementById('status')?.textContent]");
        description = [state description];
        if ([state isKindOfClass:NSArray.class] && [state[0] isEqual:@"Warm Pad"] && [state[1] intValue] >= 60)
            ready = true;
        tick();
    }
    if (!ready) {
        if (description)
            std::cerr << "Editor page state " << description.UTF8String << "\n";
        throw std::runtime_error("MANTICE editor did not load library and default patch");
    }
    require([[evaluate(web, @"document.getElementById('vst3-mode').value='2'; document.getElementById('vst3-mode').dispatchEvent(new Event('change')); 'sent'") description] isEqualToString:@"sent"],
            "Could not invoke editor control");
    for (int i = 0; i < 50 && host.controller->getParamNormalized(101) != 1.0; ++i)
        tick();
    require(host.controller->getParamNormalized(101) == 1.0, "Editor did not update host playback parameter");
    require(waitForEditor(web, @"!document.getElementById('spectrum-canvas')?.getClientRects().length"),
            "The spectrum analyzer is visible in the VST3 editor");
    // Check that the Aurora paints live DSP output at the minimum editor width.
    [window setContentSize:NSMakeSize(700, 760)];
    ViewRect narrow{0, 0, 700, 760};
    require(view->onSize(&narrow) == kResultOk, "The editor did not resize");
    for (int i = 0; i < 6; ++i)
        tick();
    evaluate(web, @"window.scopeTest = {}; const originalHostStatus = window.manticeHostStatus;"
        "window.manticeHostStatus = info => {"
        "if (info.scopeAudio) window.scopeTest.audio = [info.scopeAudio.length,info.scopeRate,info.peak];"
        "try { originalHostStatus(info); } catch (error) { window.scopeTest.error = error.message; throw error; } };");
    const auto preview = render<float>(host, 48000, 36000, kRealtime, false);
    require(preview.peak(16000, 36000) > 0.02, "The visualizer test track produced no audio");
    require(waitForEditor(web, @"!document.getElementById('spectrum-canvas')?.getClientRects().length"),
            "The spectrum analyzer is visible at the minimum editor width");
    const auto painted = waitForEditor(web, @"(() => {"
        "const c=document.getElementById('aurora-canvas');"
        "if (!c?.clientWidth || !c?.clientHeight) return false;"
        "const pixels=c.getContext('2d').getImageData(0,0,c.width,Math.floor(c.height*0.9)).data;"
        "return pixels.some((channel,i) => i%4===3 && channel>80);"
        "})()");
    if (!painted) {
        id diagnostics = evaluate(web, @"(() => {"
            "const c=document.getElementById('aurora-canvas');"
            "return JSON.stringify([window.scopeTest, document.getElementById('status').textContent,"
            "c.clientWidth,c.clientHeight,c.width,c.height,getComputedStyle(c).display]);"
            "})()");
        if ([diagnostics isKindOfClass:NSString.class])
            std::cerr << [(NSString*)diagnostics UTF8String] << "\n";
    }
    require(painted, "Live output failed to paint the Aurora at the minimum editor width");

    require(waitForEditor(web, @"document.getElementById('vst3-show-visualizer')?.checked === true"),
            "The Settings visualizer toggle is not initialized");
    evaluate(web, @"document.getElementById('btn-settings').click(); document.getElementById('vst3-show-visualizer').click()");
    require(waitForEditor(web, @"document.getElementById('play-visualizer')?.getBoundingClientRect().height === 0"),
            "The visualizer card still takes up space after hiding");
    for (int i = 0; i < 6; ++i)
        tick();
    MemoryStream visualizerState;
    require(host.component->getState(&visualizerState) == kResultOk, "Could not save visualizer preference");
    evaluate(web, @"document.getElementById('vst3-show-visualizer').click()");
    require(waitForEditor(web, @"document.getElementById('play-visualizer')?.getBoundingClientRect().height > 0"),
            "The visualizer could not be shown again");
    evaluate(web, @"window.visualizerRecallTesting = true");
    visualizerState.seek(0, IBStream::kIBSeekSet, nullptr);
    require(host.component->setState(&visualizerState) == kResultOk, "Could not restore visualizer preference");
    require(waitForEditor(web, @"!window.visualizerRecallTesting && currentParams?.name === 'Warm Pad'"
        " && document.getElementById('vst3-show-visualizer')?.checked === false"
        " && document.getElementById('play-visualizer').hidden"),
            "Project recall did not restore the hidden visualizer");
    evaluate(web, @"currentParams.name='Smoke Test Patch'; window.manticeHostSync(); true");
    bool patchStored = false;
    for (auto limit = std::chrono::steady_clock::now() + 5s; !patchStored && std::chrono::steady_clock::now() < limit;) {
        MemoryStream stored;
        require(host.component->getState(&stored) == kResultOk, "Editor failed to save project state");
        patchStored = std::string(stored.getData(), stored.getSize()).find("Smoke Test Patch") != std::string::npos;
        if (!patchStored)
            tick();
    }
    require(patchStored, "The state from the editor did not reach the component");
    require(waitForEditor(web, @"['connection-overlay','btn-share','btn-render-files','btn-support-settings','btn-problem',"
        "'btn-first-guide','btn-deep-guide','btn-files','export-support'].every(id=>!document.getElementById(id)?.getClientRects().length)"),
            "Website-only controls are visible inside the plug-in");
    evaluate(web, @"window.galleryRefreshCount = 0;"
        "window.galleryLastRefresh = () => document.getElementById('vst3-community-last-refresh').textContent;"
        "window.galleryIsOffline = () => !document.getElementById('vst3-community-offline').hidden;"
        "const nativeFetch = window.fetch.bind(window);"
        "window.galleryResponse = (value, status = 200) => new Response(JSON.stringify(value),"
        "  {status, headers:{'Content-Type':'application/json'}});"
        "window.fetch = (url, options) => {"
        "  if (url === '/api/gallery' && window.galleryFixtureTime)"
        "    return nativeFetch(url, options).then(response => response.json()).then(catalog =>"
        "      window.galleryResponse({...catalog, synced_at: window.galleryFixtureTime}));"
        "  if (url !== '/vst3/community/refresh') return nativeFetch(url, options);"
        "  window.galleryRefreshCount++;"
        "  return window.testLiveGallery ? nativeFetch(url, options)"
        "    : new Promise(resolve => { window.completeGalleryRefresh = resolve; });"
        "};");
    if (refreshCommunity)
        evaluate(web, @"window.testLiveGallery = true");
    evaluate(web, @"document.getElementById('btn-hamburger').click();"
        "document.getElementById('mobile-preset-actions').open = true");
    require(waitForEditor(web, @"document.getElementById('btn-gallery').getBoundingClientRect().width > 0"),
            "The Studio Presets menu did not expose the Gallery at minimum width");
    evaluate(web, @"document.getElementById('btn-gallery').click()");
    require(waitForEditor(web, @"window.galleryRefreshCount === 1 && document.querySelectorAll('.gallery-card').length >= 58"
        " && !document.querySelector('[data-gallery-plays]')"
        " && document.getElementById('vst3-refresh-community').getBoundingClientRect().width > 0"),
            "The offline gallery did not render and start an automatic refresh on open");

    if (!refreshCommunity) {
        evaluate(web, @"document.getElementById('gallery-close').click(); document.getElementById('btn-gallery').click()");
        require(waitForEditor(web, @"window.galleryRefreshCount === 1 && document.getElementById('vst3-refresh-community').disabled"),
                "Reopening did not reuse the pending check");
        require(waitForEditor(web, @"window.galleryLastRefresh() === 'Last refreshed: Never' && !window.galleryIsOffline()"),
                "The Gallery claimed a successful refresh or went offline before the first check finished");
        evaluate(web, @"window.completeGalleryRefresh(window.galleryResponse({ok:false,offline:true}, 503))");
        require(waitForEditor(web, @"window.galleryIsOffline() && window.galleryLastRefresh() === 'Last refreshed: Never'"
            " && document.getElementById('vst3-community-message').textContent === 'Showing bundled presets.'"
            " && !document.getElementById('vst3-refresh-community').disabled"
            " && document.querySelectorAll('.gallery-card').length >= 58"),
                "An offline refresh erased the local catalog or disabled retries");
    } else {
        require(waitForEditor(web, @"window.galleryLastRefresh() !== 'Last refreshed: Never' && !window.galleryIsOffline()"
            " && !document.getElementById('vst3-refresh-community').disabled"),
                "Opening the Gallery did not synchronize the public catalog");
    }

    evaluate(web, @"document.getElementById('vst3-refresh-community').click()");
    require(waitForEditor(web, @"window.galleryRefreshCount === 2"), "The manual refresh button did not check again");
    if (!refreshCommunity) {
        evaluate(web, @"window.galleryFixtureTime = '2026-01-01T12:00:00Z';"
            "fetch('/api/gallery').then(r=>r.json()).then(catalog=>{"
            "  window.completeGalleryRefresh(window.galleryResponse(catalog));"
            "});");
    }
    require(waitForEditor(web, @"!window.galleryIsOffline() && (window.galleryFixtureTime"
        " ? window.galleryLastRefresh() === 'Last refreshed: ' + new Date(window.galleryFixtureTime).toLocaleString()"
        " : window.galleryLastRefresh() !== 'Last refreshed: Never')"
        " && !document.getElementById('vst3-refresh-community').disabled && currentParams.name === 'Smoke Test Patch'"),
            "Manual refresh did not update the status or changed the current patch");
    evaluate(web, @"window.galleryVerifiedTime = window.galleryLastRefresh()");
    evaluate(web, @"document.getElementById('gallery-close').click(); document.getElementById('btn-gallery').click()");
    require(waitForEditor(web, @"window.galleryRefreshCount === 3"), "Opening the Gallery again did not start a fresh check");
    if (!refreshCommunity) {
        evaluate(web, @"window.completeGalleryRefresh(window.galleryResponse({ok:false,offline:true}, 503))");
        require(waitForEditor(web, @"window.galleryIsOffline() && window.galleryLastRefresh() === window.galleryVerifiedTime"
            " && document.getElementById('vst3-community-message').textContent === 'Showing cached presets.'"
            " && document.querySelectorAll('.gallery-card').length >= 58"),
                "Going offline after a refresh did not retain the cache and last refresh time");
        evaluate(web, @"document.getElementById('vst3-refresh-community').click()");
        require(waitForEditor(web, @"window.galleryRefreshCount === 4"), "The Gallery did not retry after going offline");
        evaluate(web, @"window.completeGalleryRefresh(window.galleryResponse({ok:false,error:'GitHub rate limit'}, 502))");
        require(waitForEditor(web, @"!window.galleryIsOffline() && window.galleryLastRefresh() === window.galleryVerifiedTime"
            " && document.getElementById('vst3-community-message').textContent === 'GitHub rate limit'"),
                "A GitHub response error was treated as a successful check or as offline");
    }
    evaluate(web, @"document.getElementById('gallery-close').click();"
        "activeLayerIdx = 0; showLayerParams(currentParams.layers[0]);"
        "document.querySelector('[data-subtab=filter]').click();"
        "const cutoff = document.getElementById('lp-filter_cutoff');"
        "cutoff.value = 2300; cutoff.dispatchEvent(new Event('input',{bubbles:true}));");
    for (auto limit = std::chrono::steady_clock::now() + 3s; !edits->ended && std::chrono::steady_clock::now() < limit;)
        tick();
    require(edits->began && edits->edited == layer1Cutoff && edits->ended
            && std::abs(host.controller->normalizedParamToPlain(edits->edited, edits->value) - 2300) < 0.01,
            "Moving the cutoff in the editor did not send a complete Configure gesture");
    host.controller->setParamNormalized(layer1Cutoff, host.controller->plainParamToNormalized(layer1Cutoff, 530));
    require(waitForEditor(web, @"Number(document.getElementById('lp-filter_cutoff').value) === 530"),
            "The editor did not reflect the cutoff sent from the host");
    evaluate(web, @"document.getElementById('btn-hamburger').click();"
        "document.querySelector('[data-path$=\"/Harmonic Lantern.yaml\"]').click()");
    require(waitForEditor(web, @"currentParams.name === 'Harmonic Lantern'"
        " && !document.getElementById('preset-gesture').hidden"
        " && document.getElementById('preset-gesture-label').textContent === 'Brightness'"),
            "Harmonic Lantern or its Studio gesture did not load");
    evaluate(web, @"const gesture = document.getElementById('preset-gesture-slider');"
        "gesture.value = 83; gesture.dispatchEvent(new Event('input')); gesture.dispatchEvent(new Event('change'));");
    require(waitForEditor(web, @"currentParams.layers.some(layer =>"
        " layer.fm_index === dspTrialTools.lanternBrightness(0.83).fm_index)"),
            "The Studio Brightness gesture did not edit the native preset");
    require(waitForEditor(web, @"document.getElementById('btn-header-play').getBoundingClientRect().width > 0"
        " && document.getElementById('vst3-mode').getBoundingClientRect().width > 0"),
            "Studio transport or playback mode disappeared at minimum width");
    evaluate(web, @"document.getElementById('btn-hamburger').click();"
        "document.getElementById('night-crossing-journey').click()");
    require(waitForEditor(web, @"currentJourney.name === 'Night Crossing' && currentJourney.steps.length === 3"
        " && currentJourney.steps.every(step => step.presetParams?.layers.length)"
        " && document.getElementById('now-playing').textContent === 'Night Crossing'"),
            "The Night Crossing shortcut did not load all three Journey scenes");
    evaluate(web, @"const updateStatus = window.manticeHostStatus;"
        "window.manticeHostStatus = info => { window.auditionTest = info.audition; updateStatus(info); };"
        "document.getElementById('btn-header-play').click()");
    require(waitForEditor(web, @"window.auditionTest === true"),
            "The Studio header did not start native audition");
    evaluate(web, @"document.getElementById('btn-header-stop').click()");
    require(waitForEditor(web, @"window.auditionTest === false"),
            "The Studio header did not stop native audition");
    require(view->removed() == kResultOk, "Editor did not detach");
    host.controller->setComponentHandler(nullptr);
    [window orderOut:nil];
    std::cout << "Editor verified the Studio playback, factory Journey, host automation, visualizer, state, and community gallery\n";
}
}

int main(int argc, char** argv) {
    @autoreleasepool {
        try {
            require(argc >= 2, "Usage: mantice_smoke <MANTICE.vst3> [--editor [--community]]");
            Host host(argv[1]);
            if (argc > 2) {
                testEditor(host, argc > 3 && std::string(argv[3]) == "--community");
                return 0;
            }
            const auto delay = host.processor->getLatencySamples();
            require(delay == 4096, "Unexpected latency");
            constexpr auto frames = 22000;
            const auto audio = render<float>(host, 48000, frames, kOffline, true);
            require(audio.peak(0, delay) == 0 && audio.peak(delay, frames) > 0.02, "Missing or misaligned stereo audio");
            require(audio.left != audio.right, "Stereo channels should differ");
            const auto repeated = render<double>(host, 48000, frames, kOffline, true);
            require(audio.left == repeated.left && audio.right == repeated.right, "Offline renders differed after reset");
            const auto stopped = render<float>(host, 96000, frames, kOffline, false);
            require(stopped.peak(0, frames) == 0, "Transport mode played while stopped");
            host.controller->setParamNormalized(101, 0.5);
            const auto midi = render<float>(host, 44100, frames, kOffline, false, true);
            require(midi.peak(0, delay + 39) == 0 && midi.peak(delay + 39, delay + 2501) > 0.02
                    && midi.peak(delay + 2501 + 540, frames) == 0, "MIDI note onset or release failed");
            host.controller->setParamNormalized(101, 1.0);
            const auto muted = render<float>(host, 96000, frames, kOffline, false, false, true);
            require(muted.peak(delay, delay + 1903) > 0.02 && muted.peak(delay + 1903 + 1160, frames) == 0,
                    "Bypass automation did not silence the output");
            host.controller->setParamNormalized(102, 0.0);
            const auto realtime = render<float>(host, 48000, 48000, kRealtime, false);
            require(realtime.peak(12000, 48000) > 0.02, "Realtime free-run produced no audio");

            MemoryStream state;
            host.controller->setParamNormalized(100, 0.35);
            require(host.component->getState(&state) == kResultOk, "State write failed");
            state.seek(0, IBStream::kIBSeekSet, nullptr);
            Host restored(argv[1]);
            require(restored.component->setState(&state) == kResultOk, "State restore failed");
            require(restored.controller->getParamNormalized(100) == 0.35
                    && restored.controller->getParamNormalized(101) == 1.0, "Automation parameters were not restored");
            std::cout << "VST3 audio, stereo, latency, transport, MIDI, bypass automation, realtime, and state passed\n";
            MemoryStream legacy;
            IBStreamer writer(&legacy, kLittleEndian);
            require(writer.writeInt32u(1) && writer.writeDouble(0.65) && writer.writeDouble(0.5)
                    && writer.writeDouble(0) && writer.writeInt32u(2) && writer.writeRaw("{}", 2) == 2,
                    "Could not create a v1 project state fixture");
            legacy.seek(0, IBStream::kIBSeekSet, nullptr);
            require(restored.component->setState(&legacy) == kResultOk
                    && restored.controller->getParamNormalized(100) == 0.65
                    && restored.controller->getParamNormalized(101) == 0.5, "Version 1 project state is unreadable");
            testHostControls(argv[1]);
            return 0;
        } catch (const std::exception& error) {
            std::cerr << error.what() << "\n";
            return 1;
        }
    }
}
