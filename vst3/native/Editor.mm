#include "Mantice.hpp"
#include "public.sdk/source/common/pluginview.h"

#import <AppKit/AppKit.h>
#import <WebKit/WebKit.h>

#include <algorithm>
#include <cmath>
#include <cstring>

using namespace Steinberg;

@interface ManticeEditorDelegate : NSObject <WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, WKDownloadDelegate>
@property(nonatomic, assign) Mantice::Plugin* plugin;
@property(nonatomic, weak) WKWebView* web;
@property(nonatomic, weak) NSTextField* status;
@property(nonatomic, strong) NSTimer* timer;
@property(nonatomic, strong) NSURL* endpoint;
@property(nonatomic) uint64_t revision;
@property(nonatomic) uint64_t sentScopeEnd;
@property(nonatomic) BOOL pageReady;
- (void)tick:(NSTimer*)timer;
@end

@implementation ManticeEditorDelegate
- (BOOL)isLocal:(NSURL*)url {
    return url && [url.scheme isEqualToString:@"http"]
        && [url.host isEqualToString:self.endpoint.host] && [url.port isEqual:self.endpoint.port];
}

- (void)tick:(NSTimer*)timer {
    auto* plugin = self.plugin;
    if (!plugin)
        return;

    auto url = plugin->bridge.getEditorURL();
    auto error = plugin->bridge.getError();
    if (!self.endpoint && !url.empty()) {
        self.endpoint = [NSURL URLWithString:[NSString stringWithUTF8String:url.c_str()]];
        [self.web loadRequest:[NSURLRequest requestWithURL:self.endpoint]];
    }
    if (!self.pageReady) {
        if (!error.empty())
            self.status.stringValue = [NSString stringWithUTF8String:error.c_str()] ?: @"MANTICE audio is unavailable";
        return;
    }
    const auto revision = plugin->bridge.restored.load(std::memory_order_acquire);
    if (revision > self.revision) {
        self.revision = revision;
        self.pageReady = NO;
        [self.web loadRequest:[NSURLRequest requestWithURL:self.endpoint]];
        return;
    }
    auto& bridge = plugin->bridge;
    const bool audible = bridge.audition.load(std::memory_order_relaxed);
    NSMutableArray* meters = [NSMutableArray arrayWithCapacity:Mantice::layerLimit];
    for (auto& level : bridge.meters)
        [meters addObject:@(audible || bridge.peak.load(std::memory_order_relaxed) > 0
            ? level.load(std::memory_order_relaxed) : -60.0f)];
    const bool visualizerVisible = bridge.visualizerVisible.load(std::memory_order_relaxed);
    const auto scopeEnd = bridge.scopeEnd.load(std::memory_order_acquire);
    NSString* audio = @"";
    if (visualizerVisible && scopeEnd >= Mantice::scopeSize && scopeEnd != self.sentScopeEnd) {
        const auto first = scopeEnd - Mantice::scopeSize;
        std::array<float, 2 * Mantice::scopeSize> snapshot;
        for (unsigned i = 0; i < Mantice::scopeSize; ++i) {
            const auto slot = 2 * ((first + i) % Mantice::scopeCapacity);
            snapshot[2 * i] = bridge.scope[slot].load(std::memory_order_relaxed);
            snapshot[2 * i + 1] = bridge.scope[slot + 1].load(std::memory_order_relaxed);
        }
        // The extra ring capacity lets the audio thread keep writing while the
        // editor reads. Skip a snapshot if the writer lapped it or reset.
        const auto current = bridge.scopeEnd.load(std::memory_order_acquire);
        if (current >= scopeEnd && current - first < Mantice::scopeCapacity) {
            NSData* samples = [NSData dataWithBytes:snapshot.data() length:sizeof(snapshot)];
            audio = [samples base64EncodedStringWithOptions:0];
        }
    }
    self.sentScopeEnd = visualizerVisible ? scopeEnd : 0;
    NSMutableDictionary* controls = [NSMutableDictionary dictionary];
    for (std::size_t index = 0; index < Mantice::controlCount; ++index) {
        const auto value = plugin->controlOverride(index);
        if (value >= 0.f)
            controls[[NSString stringWithFormat:@"%u", Mantice::controlId(index)]] = @(value);
    }
    NSDictionary* info = @{
        @"visualizer": @(visualizerVisible),
        @"scopeAudio": audio,
        @"scopeRate": @(bridge.scopeRate.load(std::memory_order_relaxed)),
        @"gain": @(plugin->parameter(Mantice::gainId)),
        @"mode": @(plugin->parameter(Mantice::modeId)),
        @"bypass": @(plugin->parameter(Mantice::bypassId)),
        @"controls": controls,
        @"audition": @(audible),
        @"ready": @(bridge.online.load(std::memory_order_relaxed)),
        @"peak": @(bridge.peak.load(std::memory_order_relaxed)),
        @"meters": meters,
        @"journey": @(bridge.journeyIndex.load(std::memory_order_relaxed)),
        @"late": @(bridge.lateBlocks.load(std::memory_order_relaxed)),
        @"error": [NSString stringWithUTF8String:error.c_str()] ?: @""
    };
    NSData* data = [NSJSONSerialization dataWithJSONObject:info options:0 error:nil];
    if (data) {
        NSString* json = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
        [self.web evaluateJavaScript:[@"window.manticeHostStatus?.(" stringByAppendingFormat:@"%@)", json] completionHandler:nil];
    }
}

- (void)userContentController:(WKUserContentController*)controller didReceiveScriptMessage:(WKScriptMessage*)message {
    auto* plugin = self.plugin;
    if (!plugin || !message.frameInfo.mainFrame || ![self isLocal:message.frameInfo.request.URL]
        || ![message.body isKindOfClass:NSDictionary.class])
        return;
    NSDictionary* body = (NSDictionary*) message.body;
    NSString* action = body[@"action"];
    if (![action isKindOfClass:NSString.class])
        return;
    if ([action isEqualToString:@"state"]) {
        NSString* json = body[@"json"];
        if (![json isKindOfClass:NSString.class])
            return;
        NSData* bytes = [json dataUsingEncoding:NSUTF8StringEncoding];
        std::optional<std::string> assets;
        NSString* audio = body[@"assets"];
        if ([audio isKindOfClass:NSString.class]) {
            NSData* assetBytes = [audio dataUsingEncoding:NSUTF8StringEncoding];
            if (assetBytes.length + bytes.length + 16 > Mantice::stateLimit)
                return;
            assets = std::string(static_cast<const char*>(assetBytes.bytes), assetBytes.length);
        }
        if (bytes.length >= 2 && bytes.length <= Mantice::stateLimit)
            plugin->bridge.setProgram(std::string(static_cast<const char*>(bytes.bytes), bytes.length),
                                      false, std::move(assets));
    } else if ([action isEqualToString:@"audition"]) {
        NSNumber* enabled = body[@"enabled"];
        if ([enabled isKindOfClass:NSNumber.class])
            plugin->bridge.audition.store(enabled.boolValue, std::memory_order_release);
    } else if ([action isEqualToString:@"visualizer"]) {
        NSNumber* visible = body[@"visible"];
        if ([visible isKindOfClass:NSNumber.class])
            plugin->bridge.visualizerVisible.store(visible.boolValue, std::memory_order_relaxed);
    } else if ([action isEqualToString:@"restart"]) {
        plugin->restartAudition();
    } else if ([action isEqualToString:@"parameter"]) {
        NSNumber* id = body[@"id"];
        NSNumber* value = body[@"value"];
        if ([id isKindOfClass:NSNumber.class] && [value isKindOfClass:NSNumber.class]
            && std::isfinite(value.doubleValue))
            plugin->editorChange(id.unsignedIntValue, std::clamp(value.doubleValue, 0.0, 1.0));
    }
}

- (void)webView:(WKWebView*)web didFinishNavigation:(WKNavigation*)navigation {
    self.pageReady = YES;
    self.sentScopeEnd = 0;
    self.status.hidden = YES;
    web.hidden = NO;
}

- (void)webViewWebContentProcessDidTerminate:(WKWebView*)web {
    self.pageReady = NO;
    [web loadRequest:[NSURLRequest requestWithURL:self.endpoint]];
}

- (void)webView:(WKWebView*)web decidePolicyForNavigationAction:(WKNavigationAction*)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))handler {
    NSURL* url = action.request.URL;
    if (action.shouldPerformDownload &&
        ([self isLocal:url] || [url.scheme isEqualToString:@"blob"])) {
        handler(WKNavigationActionPolicyDownload);
    } else if ([self isLocal:url]) {
        handler(WKNavigationActionPolicyAllow);
    } else {
        handler(WKNavigationActionPolicyCancel);
    }
}

- (void)webView:(WKWebView*)web decidePolicyForNavigationResponse:(WKNavigationResponse*)response
    decisionHandler:(void (^)(WKNavigationResponsePolicy))handler {
    NSString* disposition = [(NSHTTPURLResponse*)response.response valueForHTTPHeaderField:@"Content-Disposition"];
    if ([disposition hasPrefix:@"attachment"] || !response.canShowMIMEType)
        handler(WKNavigationResponsePolicyDownload);
    else
        handler(WKNavigationResponsePolicyAllow);
}

- (void)webView:(WKWebView*)web navigationAction:(WKNavigationAction*)action didBecomeDownload:(WKDownload*)download {
    download.delegate = self;
}

- (void)webView:(WKWebView*)web navigationResponse:(WKNavigationResponse*)response didBecomeDownload:(WKDownload*)download {
    download.delegate = self;
}

- (void)download:(WKDownload*)download decideDestinationUsingResponse:(NSURLResponse*)response
    suggestedFilename:(NSString*)filename completionHandler:(void (^)(NSURL*))completion {
    NSSavePanel* panel = [NSSavePanel savePanel];
    panel.nameFieldStringValue = filename.lastPathComponent;
    auto save = ^(NSModalResponse result) { completion(result == NSModalResponseOK ? panel.URL : nil); };
    if (self.web.window)
        [panel beginSheetModalForWindow:self.web.window completionHandler:save];
    else
        [panel beginWithCompletionHandler:save];
}

- (void)webView:(WKWebView*)web runOpenPanelWithParameters:(WKOpenPanelParameters*)parameters
    initiatedByFrame:(WKFrameInfo*)frame completionHandler:(void (^)(NSArray<NSURL*>*))completion {
    NSOpenPanel* panel = [NSOpenPanel openPanel];
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection;
    panel.canChooseDirectories = parameters.allowsDirectories;
    auto open = ^(NSModalResponse result) { completion(result == NSModalResponseOK ? panel.URLs : nil); };
    if (web.window)
        [panel beginSheetModalForWindow:web.window completionHandler:open];
    else
        [panel beginWithCompletionHandler:open];
}

- (void)webView:(WKWebView*)web runJavaScriptConfirmPanelWithMessage:(NSString*)message
    initiatedByFrame:(WKFrameInfo*)frame completionHandler:(void (^)(BOOL))completion {
    NSAlert* alert = [NSAlert new];
    alert.messageText = message;
    [alert addButtonWithTitle:@"OK"];
    [alert addButtonWithTitle:@"Cancel"];
    if (web.window) {
        [alert beginSheetModalForWindow:web.window completionHandler:^(NSModalResponse result) {
            completion(result == NSAlertFirstButtonReturn);
        }];
    } else {
        completion([alert runModal] == NSAlertFirstButtonReturn);
    }
}
@end

namespace Mantice {
class Editor final : public CPluginView {
public:
    explicit Editor(Plugin& owner) : CPluginView(&initialSize), plugin(&owner) {}
    ~Editor() override { close(); }

    tresult PLUGIN_API isPlatformTypeSupported(FIDString type) override {
        return type && !std::strcmp(type, kPlatformTypeNSView) ? kResultTrue : kResultFalse;
    }

    tresult PLUGIN_API attached(void* parent, FIDString type) override {
        if (!parent || ![NSThread isMainThread] || isAttached() || isPlatformTypeSupported(type) != kResultTrue)
            return kResultFalse;
        auto result = CPluginView::attached(parent, type);
        if (result != kResultOk)
            return result;

        NSView* host = (__bridge NSView*)parent;
        NSRect bounds = NSMakeRect(0, 0, rect.getWidth(), rect.getHeight());
        container = [[NSView alloc] initWithFrame:bounds];
        container.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        container.wantsLayer = YES;
        container.layer.backgroundColor = [NSColor colorWithRed:0.065 green:0.055 blue:0.049 alpha:1].CGColor;
        [host addSubview:container];

        status = [NSTextField labelWithString:@"Opening MANTICE…"];
        status.textColor = NSColor.whiteColor;
        status.font = [NSFont monospacedSystemFontOfSize:13 weight:NSFontWeightRegular];
        status.frame = NSMakeRect(24, NSHeight(bounds) - 48, NSWidth(bounds) - 48, 24);
        status.autoresizingMask = NSViewWidthSizable | NSViewMinYMargin;
        [container addSubview:status];

        WKWebViewConfiguration* config = [WKWebViewConfiguration new];
        config.websiteDataStore = [WKWebsiteDataStore nonPersistentDataStore];
        config.defaultWebpagePreferences.allowsContentJavaScript = YES;
        NSString* flags = [NSString stringWithFormat:@"window.manticeVST3 = true; window.manticeVisualizerVisible = %@;",
            plugin->bridge.visualizerVisible.load(std::memory_order_relaxed) ? @"true" : @"false"];
        [config.userContentController addUserScript:[[WKUserScript alloc]
            initWithSource:flags injectionTime:WKUserScriptInjectionTimeAtDocumentStart
            forMainFrameOnly:YES]];
        delegate = [ManticeEditorDelegate new];
        delegate.plugin = plugin;
        delegate.status = status;
        delegate.revision = plugin->bridge.restored.load(std::memory_order_acquire);
        [config.userContentController addScriptMessageHandler:delegate name:@"mantice"];
        web = [[WKWebView alloc] initWithFrame:bounds configuration:config];
        delegate.web = web;
        web.navigationDelegate = delegate;
        web.UIDelegate = delegate;
        web.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        web.hidden = YES;
        [container addSubview:web];
        plugin->bridge.editorOpen.store(true, std::memory_order_relaxed);
        plugin->bridge.openEditor();
        delegate.timer = [NSTimer timerWithTimeInterval:(1.0 / 15.0) target:delegate selector:@selector(tick:)
                                             userInfo:nil repeats:YES];
        [[NSRunLoop mainRunLoop] addTimer:delegate.timer forMode:NSRunLoopCommonModes];
        return kResultOk;
    }

    tresult PLUGIN_API removed() override {
        close();
        return CPluginView::removed();
    }

    tresult PLUGIN_API canResize() override { return kResultTrue; }

    tresult PLUGIN_API checkSizeConstraint(ViewRect* area) override {
        if (!area)
            return kInvalidArgument;
        area->right = area->left + std::clamp(area->getWidth(), 700, 2000);
        area->bottom = area->top + std::clamp(area->getHeight(), 460, 1600);
        return kResultTrue;
    }

    tresult PLUGIN_API onSize(ViewRect* area) override {
        if (!area)
            return kInvalidArgument;
        if (container)
            [container setFrameSize:NSMakeSize(area->getWidth(), area->getHeight())];
        return CPluginView::onSize(area);
    }

private:
    void close() {
        if (!delegate)
            return;
        plugin->bridge.editorOpen.store(false, std::memory_order_relaxed);
        [delegate.timer invalidate];
        delegate.timer = nil;
        delegate.plugin = nullptr;
        [web.configuration.userContentController removeScriptMessageHandlerForName:@"mantice"];
        web.navigationDelegate = nil;
        web.UIDelegate = nil;
        [web stopLoading];
        [container removeFromSuperview];
        web = nil;
        status = nil;
        container = nil;
        delegate = nil;
    }

    inline static const ViewRect initialSize{0, 0, 1160, 760};
    IPtr<Plugin> plugin;
    NSView* container = nil;
    NSTextField* status = nil;
    WKWebView* web = nil;
    ManticeEditorDelegate* delegate = nil;
};

IPlugView* PLUGIN_API Plugin::createView(FIDString name) {
    return name && std::strcmp(name, Steinberg::Vst::ViewType::kEditor) == 0 ? new Editor(*this) : nullptr;
}
}
