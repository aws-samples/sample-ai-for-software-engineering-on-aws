# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#
# RB-1 controller firmware. Two builds from the same source commit [TR §2.3]:
#   controller: cmake -B build-cm3 -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/arm-none-eabi.cmake   (rb1_fw.elf, .bin)
#   host:       cmake -B build-host -G Ninja                                                 (librb1_fil.so, tests)
cmake_minimum_required(VERSION 3.20)
project(rb1_firmware VERSION 1.0.0 LANGUAGES C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
# The team's flags are set below; keep CMake's per-configuration flags out of the way.
set(CMAKE_C_FLAGS_RELEASE "")
set(CMAKE_C_FLAGS_DEBUG "")
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "" FORCE)
endif()

set(RB1_CORE_SOURCES
  src/boot.c
  src/calibration.c
  src/controller.c
  src/estimator.c
  src/firmware.c
  src/fixed.c
  src/guard.c
  src/kat.c
  src/link.c
)
list(TRANSFORM RB1_CORE_SOURCES PREPEND "${PROJECT_SOURCE_DIR}/" OUTPUT_VARIABLE RB1_CORE_SOURCES_ABS)

if(CMAKE_CROSSCOMPILING)
  # Controller build [TR §2.1].
  set(RB1_FLASH_BASE "0x21000000" CACHE STRING
      "Address of flash offset 0: the file-backed PSRAM of the emulated board (build plan item 4)")
  # FLASH_PRIMARY_OFF (src/limits.h) plus the 512-byte image header the signing step adds [RB1-NOTES p.6 §5.3].
  math(EXPR RB1_IMAGE_ORIGIN "${RB1_FLASH_BASE} + 0x10000 + 0x200" OUTPUT_FORMAT HEXADECIMAL)
  configure_file(src/hal/mps2_an385/rb1.ld.in ${CMAKE_BINARY_DIR}/rb1.ld @ONLY)

  add_executable(rb1_fw.elf ${RB1_CORE_SOURCES} src/hal/mps2_an385/hal_mps2.c src/hal/mps2_an385/startup.c)
  target_include_directories(rb1_fw.elf PRIVATE src)
  target_compile_definitions(rb1_fw.elf PRIVATE RB1_FLASH_BASE=${RB1_FLASH_BASE}u)
  target_compile_options(rb1_fw.elf PRIVATE
    -mcpu=cortex-m3 -mthumb -Os -Wall -Wextra -Werror -ffunction-sections -fdata-sections)
  # The HAL's board code uses GCC's asm and attributes [TR §1.1].
  set_source_files_properties(src/hal/mps2_an385/hal_mps2.c src/hal/mps2_an385/startup.c
                              PROPERTIES COMPILE_OPTIONS "-std=gnu11")
  target_link_options(rb1_fw.elf PRIVATE
    -mcpu=cortex-m3 -mthumb -nostartfiles --specs=nano.specs --specs=nosys.specs
    -T${CMAKE_BINARY_DIR}/rb1.ld -Wl,--gc-sections -Wl,-Map=${CMAKE_BINARY_DIR}/rb1_fw.map -Wl,--print-memory-usage)
  set_target_properties(rb1_fw.elf PROPERTIES LINK_DEPENDS ${CMAKE_BINARY_DIR}/rb1.ld)
  add_custom_command(TARGET rb1_fw.elf POST_BUILD
    COMMAND ${CMAKE_OBJCOPY} -O binary rb1_fw.elf rb1_fw.bin
    COMMAND ${CMAKE_SIZE} rb1_fw.elf
    WORKING_DIRECTORY ${CMAKE_BINARY_DIR}
    BYPRODUCTS ${CMAKE_BINARY_DIR}/rb1_fw.bin)
else()
  # Host build for the twin and the unit tests [TR §2.2].
  set(RB1_HOST_FLAGS -Wall -Wextra -Werror -O2)
  set(RB1_SANITIZE "" CACHE STRING "Sanitizers for the unit tests, for example address,undefined")

  # The twin's library: one firmware instance behind rb1_fil.h (build plan item 3). Never built with the sanitizers,
  # so a Python harness can load it; only the rb1_fil_* functions are exported.
  add_library(rb1_host STATIC ${RB1_CORE_SOURCES} src/hal/host/hal_host.c)
  target_include_directories(rb1_host PUBLIC src src/hal/host)
  target_compile_options(rb1_host PRIVATE ${RB1_HOST_FLAGS})
  set_target_properties(rb1_host PROPERTIES POSITION_INDEPENDENT_CODE ON C_VISIBILITY_PRESET hidden)
  add_library(rb1_fil SHARED src/hal/host/rb1_fil.c)
  target_link_libraries(rb1_fil PRIVATE rb1_host)
  target_compile_options(rb1_fil PRIVATE ${RB1_HOST_FLAGS})
  set_target_properties(rb1_fil PROPERTIES C_VISIBILITY_PRESET hidden)

  enable_testing()
  add_subdirectory(tests)
endif()
