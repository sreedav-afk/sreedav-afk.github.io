#include "stm32f4xx.h"

void initializeLED(void);
void setLED(int state);
void blinkFor(int halfPeriodMs, int totalMs);
void delayMs(int n);

int main(void) {
    initializeLED();               //set pa5 output

    while(1) {
			blinkFor(1000, 5000);       //slow: 1s on 1s off for 5s
			blinkFor(200, 5000);        //fast: .2s on .2s off for 5s
    }
}


void initializeLED(void) {
    RCC->AHB1ENR |=  1;             //enable clock, turns on the power 

	//moder sets pin as output, odr sets value of output 
	
    GPIOA->MODER &= ~0x00000C00;    //CLEAR
	
	//sets pa5’s two mode bits (bits 11 and 10) to 00, 
	//and leaves every other bit alone. ~ flips the mask so only those two bits are cleared
	
    GPIOA->MODER |=  0x00000400;    //SET
	//turns on bit 10 only
	//since clear made the pair 00, it now becomes 01, which means output
}


void setLED(int state) {
    if (state)                      
        GPIOA->ODR |=  0x00000020;  //turn on LED
    else
        GPIOA->ODR &= ~0x00000020;  //turn off LED
}


void blinkFor(int halfPeriodMs, int totalMs) {
    int state = 0;                  
    int t;                         

    for (t = 0; t < totalMs; t += halfPeriodMs) {  //one pass = one ON or one OFF time
        state = !state;             //flip LED state
        setLED(state);              //apply new state to LED
        delayMs(halfPeriodMs);      //hold that state 
    }
		setLED(0);
}

//16MHz
//freezes the program for 1s
void delayMs(int n) {
    int i;
    for (; n > 0; n--)              //repeat per ms
        for (i = 0; i < 3195; i++) ;  
}



//PART 2 ----------------------------------------------------------------------------------------------------
/*
#include "stm32f4xx.h"

volatile uint32_t msTicks = 0;

void initializeLED(void);
void initializeSysTick(void);
void setLED(int state);
void delay(int milliseconds);
void blinkFor(int halfPeriodMs, int totalMs);

void SysTick_Handler(void) {
    msTicks++;                          //runs every 1 ms
}

int main(void) {
    initializeLED();
    initializeSysTick();

    while (1) {
        blinkFor(1000, 5000);           //slow: 1s on, 1s off for 5 s
        blinkFor(200, 5000);            //fast: 0.2 s on, 0.2 s off for 5 s
    }
}

void initializeLED(void) {
    RCC->AHB1ENR |= 1;                  //enable

    GPIOA->MODER &= ~0x00000C00;        //clear 
    GPIOA->MODER |=  0x00000400;        //pa5= output
}

void initializeSysTick(void) {
    SysTick->LOAD = 16000 - 1;          //16 MHz/1000=16000 counts per 1 ms
    SysTick->VAL  = 0;                  //clear current count
    SysTick->CTRL = 7;                  //bit 2: use CPU clock, bit 1: enable interrupt, bit 0: enable timer
}

void setLED(int state) {
    if (state)
        GPIOA->ODR |=  0x00000020;      //led on
    else
        GPIOA->ODR &= ~0x00000020;      //led off
}

void delay(int milliseconds) {
    uint32_t start = msTicks;
    while ((msTicks - start) < (uint32_t)milliseconds) ;   //wait until enough ms have passed
}

void blinkFor(int halfPeriodMs, int totalMs) {
    int state = 0;
    int t;

    for (t = 0; t < totalMs; t += halfPeriodMs) {
        state = !state;
        setLED(state);
        delay(halfPeriodMs);
    }
    setLED(0);                          //end each 
}
*/