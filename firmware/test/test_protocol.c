/*
 * test_protocol.c - native (host) test of the FC firmware protocol dispatcher.
 *
 * Links the real firmware protocol.c against a register-level EFM8 mock (the C
 * twin of c2rescue/esc/simulator.py) and a pair of byte FIFOs standing in for
 * USB CDC. Drives the exact AN127 flash sequence at the wire-protocol level and
 * checks identify + block write/read-back, proving the dispatcher and framing
 * are correct and interoperate with the Python host driver.
 *
 * This validates everything except the real C2 bit timing (c2_core.c), which
 * needs scope verification on hardware. Build/run: see firmware/test/Makefile.
 */
#include "../protocol.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* ---- register-level EFM8 mock (replaces c2_core.c + c2_gpio.c) ---- */
#define FPCTL 0x02
#define FPDAT 0xB4
#define INBUSY 0x02
#define OUTREADY 0x01
#define RESP_OK 0x0D
#define DEVICE_ID 0x32
#define FLASH_SIZE 16384

static uint8_t flash[FLASH_SIZE];
static int addr_sel, prog;
static uint8_t outq[300]; static int outn;
static int cmd, phase, need, taddr, tlen; static uint8_t buf[300]; static int bufn;
enum { PH_NONE, PH_PARAMS, PH_DATA, PH_ERASEKEY };

static void emit(uint8_t b){ outq[outn++] = b; }
static void fpi_reset(void){ cmd=-1; phase=PH_NONE; need=0; bufn=0; }

static void fpi_feed(uint8_t b){
    if (cmd < 0) {
        cmd = b;
        if (b==0x07 || b==0x06){ phase=PH_PARAMS; bufn=0; need=3; emit(RESP_OK); }
        else if (b==0x08){ phase=PH_PARAMS; bufn=0; need=2; emit(RESP_OK); }
        else if (b==0x03){ phase=PH_ERASEKEY; bufn=0; need=3; emit(RESP_OK); }
        else { emit(RESP_OK); fpi_reset(); }
        return;
    }
    buf[bufn++] = b; need--;
    if (need > 0) return;
    if (phase==PH_ERASEKEY){ memset(flash,0xFF,FLASH_SIZE); emit(RESP_OK); fpi_reset(); }
    else if (phase==PH_PARAMS){
        if (cmd==0x08){ int a=(buf[0]<<8)|buf[1]; int s=(a/512)*512;
            for(int i=s;i<s+512 && i<FLASH_SIZE;i++) flash[i]=0xFF;
            emit(RESP_OK); fpi_reset(); }
        else { taddr=(buf[0]<<8)|buf[1]; tlen=buf[2]?buf[2]:256; emit(RESP_OK);
            if (cmd==0x06){ for(int i=0;i<tlen;i++) emit(flash[taddr+i]); fpi_reset(); }
            else { phase=PH_DATA; bufn=0; need=tlen; } }
    } else if (phase==PH_DATA){
        for(int i=0;i<tlen;i++) flash[taddr+i]=buf[i];
        emit(RESP_OK); fpi_reset();
    }
}

/* c2_core + c2_gpio symbols the firmware links against */
void c2_gpio_set_pins(uint8_t a,uint8_t b,uint8_t c,uint8_t d){(void)a;(void)b;(void)c;(void)d;}
void c2_enter_bootloader(void){ /* host stub: no reset under test */ }
int c2_pin_probe(int lvl){ return lvl ? 1 : 0; }  /* host stub: ideal loopback */
void c2_set_bit_delay(uint32_t us){ (void)us; }    /* host stub */
void c2_delay_us(uint32_t us){ (void)us; }         /* host stub */
void c2_reset(void){ addr_sel=0; prog=0; outn=0; fpi_reset(); }
void c2_addr_write(uint8_t a){ addr_sel=a; }
uint8_t c2_addr_read(void){ return prog ? (outn?OUTREADY:0) : 0; }
void c2_data_write(uint8_t v){
    if (addr_sel==FPCTL){ if (v==0x01) prog=1; }
    else if (addr_sel==FPDAT) fpi_feed(v);
}
uint8_t c2_data_read(void){
    if (addr_sel==0x00 && !prog) return DEVICE_ID;
    if (addr_sel==FPDAT && outn){ uint8_t b=outq[0]; memmove(outq,outq+1,--outn); return b; }
    return 0xFF;
}

/* ---- transport FIFOs ---- */
static unsigned char in_fifo[4096]; static int in_head, in_tail;
static unsigned char out_fifo[4096]; static int out_tail;
static int  src(void *c){ (void)c; return in_head<in_tail ? in_fifo[in_head++] : -1; }
static void sink(void *c, unsigned char b){ (void)c; out_fifo[out_tail++]=b; }

static void queue(const unsigned char *p, int n){ memcpy(in_fifo+in_tail,p,n); in_tail+=n; }

/* send one command, run one step, capture response bytes */
static int step_cmd(const unsigned char *cmd, int n, unsigned char *resp){
    int before = out_tail;
    queue(cmd, n);
    int r = protocol_step(src, sink, NULL);
    int got = out_tail - before;
    memcpy(resp, out_fifo+before, got);
    return r==0 ? got : -1;
}

#define CHECK(cond) do{ if(!(cond)){ printf("FAIL line %d: %s\n",__LINE__,#cond); fails++; } else passes++; }while(0)

int main(void){
    int passes=0, fails=0;
    unsigned char r[300];

    memset(flash,0xFF,FLASH_SIZE);

    /* PING -> 00 'C' '2' */
    { unsigned char c[]={0x10}; int g=step_cmd(c,1,r);
      CHECK(g==3 && r[0]==0x00 && r[1]=='C' && r[2]=='2'); }

    /* SET_PINS -> 00 */
    { unsigned char c[]={0x20, 1,10, 1,11}; int g=step_cmd(c,5,r); CHECK(g==1 && r[0]==0); }

    /* identify: RESET, ADDR_WRITE 0x00, DATA_READ -> 0x32 */
    { unsigned char c[]={0x01}; step_cmd(c,1,r); }
    { unsigned char c[]={0x02,0x00}; step_cmd(c,2,r); }
    { unsigned char c[]={0x05}; int g=step_cmd(c,1,r);
      CHECK(g==2 && r[0]==0x00 && r[1]==0x32); }

    /* enter programming: ADDR_WRITE FPCTL, DATA_WRITE 0x02,0x04,0x01 */
    { unsigned char c[]={0x02,0x02}; step_cmd(c,2,r); }
    { unsigned char w2[]={0x04,0x02}, w4[]={0x04,0x04}, w1[]={0x04,0x01};
      step_cmd(w2,2,r); step_cmd(w4,2,r); step_cmd(w1,2,r); }

    /* device erase via FPDAT: cmd 0x03, expect 0x0D, key DE AD A5, expect 0x0D */
    { unsigned char c[]={0x02,0xB4}; step_cmd(c,2,r); }          /* addr=FPDAT */
    { unsigned char c[]={0x04,0x03}; step_cmd(c,2,r); }          /* write cmd */
    { unsigned char c[]={0x05}; int g=step_cmd(c,1,r); CHECK(g==2 && r[1]==0x0D); }
    { unsigned char k0[]={0x04,0xDE},k1[]={0x04,0xAD},k2[]={0x04,0xA5};
      step_cmd(k0,2,r); step_cmd(k1,2,r); step_cmd(k2,2,r); }
    { unsigned char c[]={0x05}; int g=step_cmd(c,1,r); CHECK(g==2 && r[1]==0x0D); }

    /* block write 4 bytes (0x11..0x14) at 0x0100 */
    unsigned char payload[4]={0x11,0x22,0x33,0x44};
    { unsigned char c[]={0x04,0x07}; step_cmd(c,2,r); }          /* BLOCK_WRITE */
    { unsigned char c[]={0x05}; int g=step_cmd(c,1,r); CHECK(g==2 && r[1]==0x0D); }
    { unsigned char ah[]={0x04,0x01},al[]={0x04,0x00},ln[]={0x04,0x04};
      step_cmd(ah,2,r); step_cmd(al,2,r); step_cmd(ln,2,r); }
    { unsigned char c[]={0x05}; int g=step_cmd(c,1,r); CHECK(g==2 && r[1]==0x0D); } /* header ok */
    for(int i=0;i<4;i++){ unsigned char c[]={0x04,payload[i]}; step_cmd(c,2,r); }
    { unsigned char c[]={0x05}; int g=step_cmd(c,1,r); CHECK(g==2 && r[1]==0x0D); } /* data ok */

    /* block read back 4 bytes at 0x0100 and compare */
    { unsigned char c[]={0x04,0x06}; step_cmd(c,2,r); }          /* BLOCK_READ */
    { unsigned char c[]={0x05}; step_cmd(c,1,r); }               /* 0x0D */
    { unsigned char ah[]={0x04,0x01},al[]={0x04,0x00},ln[]={0x04,0x04};
      step_cmd(ah,2,r); step_cmd(al,2,r); step_cmd(ln,2,r); }
    { unsigned char c[]={0x05}; step_cmd(c,1,r); }               /* header 0x0D */
    unsigned char readback[4];
    for(int i=0;i<4;i++){ unsigned char c[]={0x05}; step_cmd(c,1,r); readback[i]=r[1]; }
    CHECK(memcmp(readback,payload,4)==0);
    CHECK(flash[0x0100]==0x11 && flash[0x0103]==0x44);

    printf("\nprotocol dispatcher test: %d passed, %d failed\n", passes, fails);
    return fails ? 1 : 0;
}
