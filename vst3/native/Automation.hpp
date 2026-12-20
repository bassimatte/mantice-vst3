#pragma once

#include <array>
#include <cmath>
#include <cstdint>

namespace Mantice {
constexpr unsigned layerLimit = 24;
constexpr uint32_t globalParamBase = 200, layerParamBase = 1000, layerParamStride = 128;
constexpr float noOverride = -1.f;

struct Control {
    const char* title;
    const char* unit;
    double min, max, initial;
    bool logarithmic;

    double plain(double value) const {
        return logarithmic ? min * std::pow(max / min, value) : min + (max - min) * value;
    }

    double normalized(double value) const {
        return logarithmic ? std::log(value / min) / std::log(max / min) : (value - min) / (max - min);
    }
};

#define CONTROL_ENTRY(key, title, unit, min, max, value, log, input) Control{title, unit, min, max, value, log},
#define GLOBAL CONTROL_ENTRY
#define LAYER(...)
inline constexpr auto globalControls = std::array{
#include "../automation.def"
};
#undef GLOBAL
#undef LAYER
#define GLOBAL(...)
#define LAYER CONTROL_ENTRY
inline constexpr auto layerControls = std::array{
#include "../automation.def"
};
#undef GLOBAL
#undef LAYER
#undef CONTROL_ENTRY

static_assert(layerControls.size() <= layerParamStride);
constexpr auto controlCount = globalControls.size() + layerLimit * layerControls.size();
using ControlValues = std::array<float, controlCount>;

inline int controlIndex(uint32_t id) {
    if (id >= globalParamBase && id < globalParamBase + globalControls.size())
        return static_cast<int>(id - globalParamBase);
    if (id < layerParamBase)
        return -1;
    const auto offset = id - layerParamBase;
    const auto layer = offset / layerParamStride, control = offset % layerParamStride;
    if (layer >= layerLimit || control >= layerControls.size())
        return -1;
    return static_cast<int>(globalControls.size() + layer * layerControls.size() + control);
}

inline uint32_t controlId(std::size_t index) {
    if (index < globalControls.size())
        return globalParamBase + static_cast<uint32_t>(index);
    const auto slot = index - globalControls.size();
    return layerParamBase + static_cast<uint32_t>(slot / layerControls.size() * layerParamStride
                                                + slot % layerControls.size());
}

inline const Control& controlDescription(std::size_t index) {
    return index < globalControls.size() ? globalControls[index]
                                        : layerControls[(index - globalControls.size()) % layerControls.size()];
}
}
