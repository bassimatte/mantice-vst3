cmake_minimum_required(VERSION 3.25)
set(CMAKE_OSX_DEPLOYMENT_TARGET "14.0" CACHE STRING "Minimum macOS version")
project(Mantice VERSION 1.1.2 LANGUAGES CXX OBJCXX)

if(NOT APPLE)
    message(FATAL_ERROR "The MANTICE VST3 editor and runtime package currently target macOS.")
endif()

set(VST3_SDK_DIR "" CACHE PATH "Directory of a recursive Steinberg VST3 SDK checkout")
if(NOT EXISTS "${VST3_SDK_DIR}/public.sdk/source/main/macmain.cpp")
    message(FATAL_ERROR "Set VST3_SDK_DIR to a recursive checkout of Steinberg's VST3 SDK (v3.8.0_build_66).")
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_OBJCXX_STANDARD 17)
set(SMTG_CREATE_PLUGIN_LINK OFF CACHE BOOL "" FORCE)
set(SMTG_RUN_VST_VALIDATOR OFF CACHE BOOL "" FORCE)
set(SMTG_ENABLE_VSTGUI_SUPPORT OFF CACHE BOOL "" FORCE)
set(SMTG_ENABLE_VST3_PLUGIN_EXAMPLES OFF CACHE BOOL "" FORCE)
set(SMTG_ENABLE_VST3_HOSTING_EXAMPLES OFF CACHE BOOL "" FORCE)
set(SMTG_ENABLE_AUV2_BUILDS OFF CACHE BOOL "" FORCE)
add_subdirectory("${VST3_SDK_DIR}" vst3sdk EXCLUDE_FROM_ALL)
list(APPEND CMAKE_MODULE_PATH "${VST3_SDK_DIR}/cmake/modules")
include(SMTG_AddVST3Library)
include(SMTG_Bundle)
smtg_setup_platform_toolset()
set(public_sdk_SOURCE_DIR "${VST3_SDK_DIR}/public.sdk")

smtg_add_vst3plugin(MANTICE
    native/Bridge.cpp
    native/Mantice.cpp
    native/Editor.mm
    "${VST3_SDK_DIR}/public.sdk/source/vst/vstsinglecomponenteffect.cpp")
target_compile_options(MANTICE PRIVATE "$<$<COMPILE_LANGUAGE:OBJCXX>:-fobjc-arc>")
target_link_libraries(MANTICE PRIVATE sdk "-framework AppKit" "-framework WebKit" "-framework CoreFoundation")
smtg_target_set_bundle(MANTICE BUNDLE_IDENTIFIER "com.bassimatte.mantice.vst3" COMPANY_NAME "Matteo Bassi")

add_executable(mantice_smoke EXCLUDE_FROM_ALL
    tests/HostSmoke.mm
    "${VST3_SDK_DIR}/public.sdk/source/vst/hosting/module_mac.mm"
    "${VST3_SDK_DIR}/public.sdk/source/common/memorystream.cpp")
target_compile_options(mantice_smoke PRIVATE "$<$<COMPILE_LANGUAGE:OBJCXX>:-fobjc-arc>")
target_link_libraries(mantice_smoke PRIVATE sdk_hosting "-framework AppKit" "-framework WebKit" "-framework CoreFoundation")
