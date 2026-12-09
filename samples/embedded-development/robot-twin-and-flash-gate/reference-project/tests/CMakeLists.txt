# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# Unit tests against the host HAL, which is the fake of [TR §4.4], with Unity (ThrowTheSwitch, MIT). The build
# environment (tools/Dockerfile) has Unity 2.6.1 in /opt/unity.
set(UNITY_DIR "/opt/unity" CACHE PATH "Unity source tree (with src/unity.c)")
if(NOT EXISTS "${UNITY_DIR}/src/unity.c")
  message(FATAL_ERROR "Unity not found in ${UNITY_DIR}; build in the container of tools/Dockerfile or set UNITY_DIR")
endif()

add_library(unity STATIC ${UNITY_DIR}/src/unity.c)
target_include_directories(unity PUBLIC ${UNITY_DIR}/src)
# The tests compare against values in double; the firmware itself never uses floating point [TR §1.3].
target_compile_definitions(unity PUBLIC UNITY_INCLUDE_DOUBLE)
if(RB1_SANITIZE)
  # Every object of a test binary has the sanitizers, the test framework included [TR §2.2].
  target_compile_options(unity PRIVATE -fsanitize=${RB1_SANITIZE} -fno-omit-frame-pointer -g)
endif()

# The tests link their own copy of the firmware, built with the sanitizers when RB1_SANITIZE is set.
add_library(rb1_host_test STATIC ${RB1_CORE_SOURCES_ABS} ${PROJECT_SOURCE_DIR}/src/hal/host/hal_host.c
            ${PROJECT_SOURCE_DIR}/src/hal/host/rb1_fil.c)
target_include_directories(rb1_host_test PUBLIC ${PROJECT_SOURCE_DIR}/src ${PROJECT_SOURCE_DIR}/src/hal/host)
target_compile_options(rb1_host_test PRIVATE ${RB1_HOST_FLAGS})
if(RB1_SANITIZE)
  target_compile_options(rb1_host_test PRIVATE -fsanitize=${RB1_SANITIZE} -fno-omit-frame-pointer -g)
endif()

set(RB1_TESTS test_fixed test_link test_calibration test_guard test_estimator test_controller test_boot
    test_firmware test_fil test_kat)
# The known-answer value's generator: built like the tests, so it computes what they check.
add_executable(rb1_kat rb1_kat.c)
target_link_libraries(rb1_kat PRIVATE rb1_host_test)
target_compile_options(rb1_kat PRIVATE ${RB1_HOST_FLAGS})
if(RB1_SANITIZE)
  target_compile_options(rb1_kat PRIVATE -fsanitize=${RB1_SANITIZE} -fno-omit-frame-pointer -g)
  target_link_options(rb1_kat PRIVATE -fsanitize=${RB1_SANITIZE})
endif()
foreach(t ${RB1_TESTS})
  add_executable(${t} ${t}.c test_support.c)
  target_link_libraries(${t} PRIVATE rb1_host_test unity m)
  target_compile_options(${t} PRIVATE ${RB1_HOST_FLAGS})
  if(RB1_SANITIZE)
    target_compile_options(${t} PRIVATE -fsanitize=${RB1_SANITIZE} -fno-omit-frame-pointer -g)
    target_link_options(${t} PRIVATE -fsanitize=${RB1_SANITIZE})
  endif()
  add_test(NAME ${t} COMMAND ${t})
endforeach()

# The twin's library loaded the way the twin loads it: with Python ctypes.
find_package(Python3 REQUIRED COMPONENTS Interpreter)
add_test(NAME test_fil_ctypes COMMAND Python3::Interpreter ${CMAKE_CURRENT_SOURCE_DIR}/test_fil_ctypes.py
         $<TARGET_FILE:rb1_fil>)
