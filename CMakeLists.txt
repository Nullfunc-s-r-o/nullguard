cmake_minimum_required(VERSION 3.14)

project("NullGuard_Core")

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(Python3 COMPONENTS Interpreter Development REQUIRED)

include(FetchContent)
FetchContent_Declare(
    pybind11
    GIT_REPOSITORY https://github.com/pybind/pybind11.git
    GIT_TAG        v2.11.1
)
FetchContent_MakeAvailable(pybind11)

include_directories(include)

pybind11_add_module(nullguard_core 
    "src/main.cpp"
    "src/LogWatcher.cpp"
    "src/SystemMonitor.cpp"
)

set_target_properties(nullguard_core PROPERTIES 
    LIBRARY_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}"
)

# pybind11 passes a plain -flto to GCC, which warns that the link step runs serially.
if(CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
    include(CheckCXXCompilerFlag)
    # The check must link with the flag too: older GCC only rejects it there.
    set(CMAKE_REQUIRED_LINK_OPTIONS -flto=auto)
    check_cxx_compiler_flag(-flto=auto HAS_FLTO_AUTO)
    unset(CMAKE_REQUIRED_LINK_OPTIONS)
    if(HAS_FLTO_AUTO)
        target_link_options(nullguard_core PRIVATE -flto=auto)
    endif()
endif()
