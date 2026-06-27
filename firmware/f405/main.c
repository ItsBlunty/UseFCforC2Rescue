/*
 * main.c - c2rescue FC programmer firmware (STM32F405, 8 MHz HSE).
 *
 * Brings up the 168 MHz/48 MHz-USB clock tree, the OTG_FS peripheral on
 * PA11/PA12, and TinyUSB CDC, then runs the c2rescue wire protocol in lockstep
 * over the virtual serial port. The host drives the AN127 C2 flash sequence.
 *
 * Crystal assumption: 8 MHz HSE (the common Betaflight F405 value). Boards with
 * a different crystal need M/N/P/Q adjusted below or USB will not enumerate.
 */
#include "stm32f4xx.h"
#include "tusb.h"
#include "protocol.h"
#include "c2_gpio.h"

/* ---- clock: HSE 8 MHz -> SYSCLK 168 MHz, USB 48 MHz ---- */
static void clock_init(void){
  RCC->CR |= RCC_CR_HSEON;
  while(!(RCC->CR & RCC_CR_HSERDY)){}

  /* power scale + flash latency for 168 MHz */
  RCC->APB1ENR |= RCC_APB1ENR_PWREN;
  PWR->CR |= PWR_CR_VOS;
  FLASH->ACR = FLASH_ACR_PRFTEN | FLASH_ACR_ICEN | FLASH_ACR_DCEN | FLASH_ACR_LATENCY_5WS;

  /* PLL: /M=8, xN=336, /P=2 (168 MHz), /Q=7 (48 MHz), source HSE */
  RCC->PLLCFGR = (8u) | (336u << 6) | (0u << 16) /*P=2*/ | (RCC_PLLCFGR_PLLSRC_HSE) | (7u << 24);
  RCC->CR |= RCC_CR_PLLON;
  while(!(RCC->CR & RCC_CR_PLLRDY)){}

  /* AHB /1 (168), APB1 /4 (42), APB2 /2 (84) */
  RCC->CFGR |= RCC_CFGR_PPRE1_DIV4 | RCC_CFGR_PPRE2_DIV2;
  RCC->CFGR |= RCC_CFGR_SW_PLL;
  while((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_PLL){}

  SystemCoreClock = 168000000u;
}

/* ---- OTG_FS pins PA11(DM)/PA12(DP) AF10, peripheral clock ---- */
static void usb_init(void){
  RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN;
  GPIOA->MODER &= ~((3u<<(11*2)) | (3u<<(12*2)));
  GPIOA->MODER |=  ((2u<<(11*2)) | (2u<<(12*2)));     /* AF mode */
  GPIOA->OSPEEDR |= (3u<<(11*2)) | (3u<<(12*2));      /* very high speed */
  GPIOA->AFR[1] &= ~((0xFu<<((11-8)*4)) | (0xFu<<((12-8)*4)));
  GPIOA->AFR[1] |=  ((10u<<((11-8)*4)) | (10u<<((12-8)*4)));  /* AF10 OTG_FS */
  RCC->AHB2ENR |= RCC_AHB2ENR_OTGFSEN;
}

void OTG_FS_IRQHandler(void){ tud_int_handler(0); }

/* ---- CDC <-> protocol glue (blocking single-byte, pumps USB) ---- */
static int cdc_get(void *ctx){
  (void)ctx;
  while(!tud_cdc_available()){ tud_task(); }
  return (int)tud_cdc_read_char();
}
static void cdc_put(void *ctx, unsigned char b){
  (void)ctx;
  tud_cdc_write_char((char)b);
  tud_cdc_write_flush();
}

int main(void){
  c2_check_bootloader();  /* FIRST: if the host asked for DFU, jump to the STM32
                             bootloader now, before any clock/USB bring-up. */
  clock_init();
  c2_gpio_init();   /* REQUIRED: enables DWT cycle counter + sets cycles_per_us
                       so c2_delay_us()/c2_bit_delay() actually delay. Without
                       this every C2 delay is 0 -> reset pulse & bit timing
                       collapse and the EFM8 never enters/answers C2 debug. */
  usb_init();
  /* enable OTG_FS interrupt */
  NVIC_SetPriority(OTG_FS_IRQn, 2);
  NVIC_EnableIRQ(OTG_FS_IRQn);

  tusb_init();

  for(;;){
    tud_task();
    if(tud_cdc_connected() && tud_cdc_available()){
      protocol_step(cdc_get, cdc_put, NULL);
    }
  }
}
