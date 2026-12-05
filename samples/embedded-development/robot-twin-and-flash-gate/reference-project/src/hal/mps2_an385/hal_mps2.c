/* SPDX-License-Identifier: MIT-0 */
/* Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. */
/*
 * HAL of the emulated controller board: QEMU's mps2-an385 (Cortex-M3, 25 MHz, Arm CMSDK peripherals; register maps
 * from QEMU hw/arm/mps2.c, hw/timer/cmsdk-apb-*.c, hw/char/cmsdk-apb-uart.c and hw/watchdog/cmsdk-apb-watchdog.c,
 * and the Cortex-M System Design Kit Technical Reference Manual, Arm DDI 0479).
 *
 * The emulated board has no IMU, encoders, motors or battery. Their functions here are stand-ins so the Cortex-M build
 * can run its self-test and answer on the link: the IMU reads the robot resting on its stand (leaning back 32 deg,
 * at rest), the encoders do not move, the battery reads its nominal voltage and the motor outputs go nowhere. Results
 * on this board are of the emulation tier [RB1-NOTES p.8 §7.1]: they show the Cortex-M build, the flash path and the
 * trial start, never balance.
 *
 * The flash is the board's 16 MiB PSRAM backed by a file on the host (build plan item 4), mapped at RB1_FLASH_BASE,
 * so a flash write is a store into that memory.
 */
#include <string.h>

#include "hal.h"
#include "limits.h"

#ifndef RB1_FLASH_BASE
#error "RB1_FLASH_BASE must be set by the build (the address of flash offset 0)"
#endif

#define REG32(addr) (*(volatile uint32_t *)(uintptr_t)(addr))

#define SYSCLK_HZ 25000000u
#define US_PER_S 1000000u
#define SYSCLK_PER_US (SYSCLK_HZ / US_PER_S)

/* CMSDK APB timer 0, the loop interrupt (IRQ 8). */
#define TIMER0_BASE 0x40000000u
#define TIMER_CTRL 0x00u
#define TIMER_RELOAD 0x08u
#define TIMER_INTCLEAR 0x0Cu
#define TIMER_CTRL_EN 0x1u
#define TIMER_CTRL_IRQEN 0x8u
#define TIMER0_IRQ 8u

/* CMSDK dual timer, timer 1 free-running as the microsecond clock. */
#define DUALTIMER_BASE 0x40002000u
#define DT1_LOAD 0x00u
#define DT1_VALUE 0x04u
#define DT1_CONTROL 0x08u
#define DT_CTRL_EN 0x80u
#define DT_CTRL_32BIT 0x02u

/* CMSDK UART 0. */
#define UART0_BASE 0x40004000u
#define UART_DATA 0x00u
#define UART_STATE 0x04u
#define UART_CTRL 0x08u
#define UART_BAUDDIV 0x10u
#define UART_STATE_TXFULL 0x1u
#define UART_STATE_RXFULL 0x2u
#define UART_CTRL_TXEN 0x1u
#define UART_CTRL_RXEN 0x2u
#define UART_BAUD 115200u /* LINK */

/* CMSDK watchdog, wired to the NMI on this board: the NMI at the first time-out, a reset at the second. */
#define WDOG_BASE 0x40008000u
#define WDOG_LOAD 0x000u
#define WDOG_CTRL 0x008u
#define WDOG_INTCLR 0x00Cu
#define WDOG_LOCK 0xC00u
#define WDOG_UNLOCK_KEY 0x1ACCE551u
#define WDOG_CTRL_INTEN 0x1u
#define WDOG_CTRL_RESEN 0x2u
#define WDOG_TIMEOUT_US 50000u /* design choice: a reset 100 ms after the last feed */

#define NVIC_ISER0 0xE000E100u
#define SCB_AIRCR 0xE000ED0Cu
#define AIRCR_SYSRESETREQ 0x05FA0004u

/* The IMU stand-in: on the stand, leaning back 32 deg (STAND-TILT), at rest: x = -g sin(-32), z = g cos(-32). */
#define STANDIN_ACCEL_X 2171
#define STANDIN_ACCEL_Z 3474

void hal_init(void)
{
    REG32(DUALTIMER_BASE + DT1_LOAD) = UINT32_MAX;
    REG32(DUALTIMER_BASE + DT1_CONTROL) = DT_CTRL_EN | DT_CTRL_32BIT;

    REG32(UART0_BASE + UART_BAUDDIV) = SYSCLK_HZ / UART_BAUD;
    REG32(UART0_BASE + UART_CTRL) = UART_CTRL_TXEN | UART_CTRL_RXEN;

    REG32(WDOG_BASE + WDOG_LOCK) = WDOG_UNLOCK_KEY;
    REG32(WDOG_BASE + WDOG_LOAD) = SYSCLK_PER_US * WDOG_TIMEOUT_US;
    REG32(WDOG_BASE + WDOG_CTRL) = WDOG_CTRL_INTEN | WDOG_CTRL_RESEN;
    REG32(WDOG_BASE + WDOG_LOCK) = 0;

    REG32(TIMER0_BASE + TIMER_RELOAD) = SYSCLK_PER_US * LOOP_PERIOD_US - 1u;
    REG32(TIMER0_BASE + TIMER_CTRL) = TIMER_CTRL_EN | TIMER_CTRL_IRQEN;
    REG32(NVIC_ISER0) = 1u << TIMER0_IRQ;
}

void hal_timer_irq_clear(void)
{
    REG32(TIMER0_BASE + TIMER_INTCLEAR) = 1u;
}

uint32_t hal_time_us(void)
{
    /* The dual timer counts down at 25 MHz and wraps every 171.8 s. Its elapsed ticks are added up into microseconds,
     * keeping the remainder, so the result wraps at 2^32 as hal.h says. Called every loop cycle, from the loop
     * interrupt only, so the statics need no lock. */
    static uint32_t last_ticks;
    static uint32_t rem_ticks;
    static uint32_t us;
    const uint32_t ticks = UINT32_MAX - REG32(DUALTIMER_BASE + DT1_VALUE);
    const uint32_t elapsed = (ticks - last_ticks) + rem_ticks;
    last_ticks = ticks;
    us += elapsed / SYSCLK_PER_US;
    rem_ticks = elapsed % SYSCLK_PER_US;
    return us;
}

bool hal_imu_read(hal_imu_raw_t *out)
{
    memset(out, 0, sizeof *out);
    out->accel[0] = STANDIN_ACCEL_X;
    out->accel[2] = STANDIN_ACCEL_Z;
    return true;
}

void hal_encoders_read(int32_t *left, int32_t *right)
{
    *left = 0;
    *right = 0;
}

uint16_t hal_battery_mv(void)
{
    return BATTERY_NOMINAL_MV;
}

void hal_motor_write(int16_t left, int16_t right)
{
    (void)left;
    (void)right;
}

void hal_motor_enable(bool on)
{
    (void)on;
}

size_t hal_uart_read(uint8_t *buf, size_t max)
{
    size_t n = 0;
    while (n < max && (REG32(UART0_BASE + UART_STATE) & UART_STATE_RXFULL)) {
        buf[n++] = (uint8_t)REG32(UART0_BASE + UART_DATA);
    }
    return n;
}

size_t hal_uart_write(const uint8_t *buf, size_t len)
{
    for (size_t i = 0; i < len; i++) {
        while (REG32(UART0_BASE + UART_STATE) & UART_STATE_TXFULL) {
        }
        REG32(UART0_BASE + UART_DATA) = buf[i];
    }
    return len;
}

bool hal_flash_read(uint32_t off, uint8_t *buf, size_t len)
{
    if (off > FLASH_END || len > FLASH_END - off) {
        return false;
    }
    memcpy(buf, (const void *)(uintptr_t)(RB1_FLASH_BASE + off), len);
    return true;
}

bool hal_flash_write(uint32_t off, const uint8_t *buf, size_t len)
{
    if (off > FLASH_END || len > FLASH_END - off) {
        return false;
    }
    volatile uint8_t *dst = (volatile uint8_t *)(uintptr_t)(RB1_FLASH_BASE + off);
    for (size_t i = 0; i < len; i++) {
        dst[i] = (uint8_t)(dst[i] & buf[i]);
    }
    return true;
}

void hal_watchdog_feed(void)
{
    REG32(WDOG_BASE + WDOG_LOCK) = WDOG_UNLOCK_KEY;
    REG32(WDOG_BASE + WDOG_INTCLR) = 1u;
    REG32(WDOG_BASE + WDOG_LOCK) = 0;
}

void hal_reset(void)
{
    __asm volatile("dsb");
    REG32(SCB_AIRCR) = AIRCR_SYSRESETREQ;
    __asm volatile("dsb");
    for (;;) {
    }
}

uint32_t hal_irq_save(void)
{
    uint32_t primask;
    __asm volatile("mrs %0, primask\n cpsid i" : "=r"(primask)::"memory");
    return primask;
}

void hal_irq_restore(uint32_t state)
{
    __asm volatile("msr primask, %0" ::"r"(state) : "memory");
}
