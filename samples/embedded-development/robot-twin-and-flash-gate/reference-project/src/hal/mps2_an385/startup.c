/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * Vector table, reset handler and main loop of the Cortex-M3 build. Board code: the GCC attributes here are the
 * compiler extensions [TR §1.1] allows in the HAL. The bootloader starts the image at the vector table after its
 * header [RB1-NOTES p.6 §5.3]; the reset handler points VTOR at this table, as MCUboot leaves it at its own.
 */
#include <stdint.h>
#include <string.h>

#include "firmware.h"
#include "hal.h"

extern uint32_t rb1_stack_top;
extern uint32_t rb1_data_load;
extern uint32_t rb1_data_start;
extern uint32_t rb1_data_end;
extern uint32_t rb1_bss_start;
extern uint32_t rb1_bss_end;

void hal_timer_irq_clear(void);
void Reset_Handler(void);
void Default_Handler(void);
void NMI_Handler(void);
void TIMER0_Handler(void);
extern const void *const vector_table[];

#define SCB_VTOR (*(volatile uint32_t *)0xE000ED08u)

static firmware_t fw;

void Default_Handler(void)
{
    /* An unexpected exception: motors off, then stop here; after hal_init() the watchdog resets the board. */
    hal_motor_write(0, 0);
    hal_motor_enable(false);
    for (;;) {
    }
}

void NMI_Handler(void)
{
    /* The watchdog's first time-out: motors off, then wait for its second time-out to reset the board. */
    hal_motor_write(0, 0);
    hal_motor_enable(false);
    for (;;) {
    }
}

void TIMER0_Handler(void)
{
    hal_timer_irq_clear();
    fw_tick(&fw);
}

void Reset_Handler(void)
{
    __asm volatile("cpsid i");
    SCB_VTOR = (uint32_t)(uintptr_t)vector_table;
    const size_t data_len = (size_t)((uintptr_t)&rb1_data_end - (uintptr_t)&rb1_data_start);
    memcpy(&rb1_data_start, &rb1_data_load, data_len);
    memset(&rb1_bss_start, 0, (size_t)((uintptr_t)&rb1_bss_end - (uintptr_t)&rb1_bss_start));

    hal_init();
    fw_init(&fw);
    __asm volatile("cpsie i");
    for (;;) {
        fw_background(&fw);
    }
}

/* Cortex-M3 exceptions, then the 32 interrupts of the AN385 image; TIMER0 is interrupt 8. */
__attribute__((section(".isr_vector"), used)) const void *const vector_table[16 + 32] = {
    [0] = &rb1_stack_top,
    [1] = (const void *)Reset_Handler,
    [2] = (const void *)NMI_Handler,      /* the watchdog's first time-out; the second resets */
    [3] = (const void *)Default_Handler,  /* HardFault */
    [4] = (const void *)Default_Handler,  /* MemManage */
    [5] = (const void *)Default_Handler,  /* BusFault */
    [6] = (const void *)Default_Handler,  /* UsageFault */
    [11] = (const void *)Default_Handler, /* SVCall */
    [14] = (const void *)Default_Handler, /* PendSV */
    [15] = (const void *)Default_Handler, /* SysTick */
    [16 + 8] = (const void *)TIMER0_Handler,
};
