#include "stm32f4xx.h"

volatile uint32_t msTicks = 0;     //count ms, uses systick
volatile uint8_t  ledState = 0;    //0 = off, 1 = slow, 2 = fast, 3 = steady on
uint32_t lastToggle = 0;           //time of the last LED toggle

void SysTick_Handler(void) {
    msTicks++;                     //runs every 1 ms
}

void initializeSysTick(void) {
    SysTick->LOAD = 16000 - 1;     //16 MHz clock/16000=1 ms
    SysTick->VAL  = 0;
    SysTick->CTRL = 0x7;           //enable counter + interrupt + processor clock
}

void initializeGPIO(void) {
	//clock for GPIOA and GPIOC
    RCC->AHB1ENR |= (1 << 0) | (1 << 2);   //moves 1 0 positions to the left, 1 2 positions to the left
		//pa5 controls the LED port A pin 5
		//pc13 reads the input

    //pa5 as output (MODER bits 11:10 = 01)
    GPIOA->MODER &= ~(3 << 10); //3 is 11, shifts 11 to 10 aqnd 11, ~reverses bits, &= clears
    GPIOA->MODER |=  (1 << 10); //1 is 01, shifts 1 to 10, |= sets bit to 1

    //pc13 as input (MODER bits 27:26 = 00)
    GPIOC->MODER &= ~(3 << 26); //same as line 24, clears both 

    //pc13 pull-up (PUPDR bits 27:26 = 01), pull up keeps input HIGH so 01
    GPIOC->PUPDR &= ~(3 << 26);//clears both
    GPIOC->PUPDR |=  (1 << 26);//sets to 1
}

void checkButton(void) {
    static uint8_t  lastPressed = 0;
    static uint32_t lastPressTime = 0;

    //pin reads 0 when the button is pressed
    uint8_t pressed = !(GPIOC->IDR & (1 << 13));

    //act only on the moment of press (not while held), with 50 ms debounce
    if (pressed && !lastPressed && (msTicks - lastPressTime >= 50)) {
        lastPressTime = msTicks;
        ledState = (ledState + 1) % 4;     // 0 -> 1 -> 2 -> 3 -> 0

        //start each blink pattern from LED on, with a fresh timer
        if (ledState == 1 || ledState == 2) {
            GPIOA->ODR |= (1 << 5);//shifts 1 to pos 5 ,turns LED on
            lastToggle = msTicks;
        }
    }
    lastPressed = pressed;
}

void updateLEDPattern(void) {
    uint32_t interval;

    switch (ledState) {
        case 0:                            //off
            GPIOA->ODR &= ~(1 << 5);//turns off sets to 0
            break;

        case 1:                            //slow blink: 1 s on, 1 s off
        case 2:                            //fast blink: 0.2 s on, 0.2 s off
            interval = (ledState == 1)?1000: 200;
            if (msTicks - lastToggle >= interval) {
                GPIOA->ODR ^= (1 << 5); //TOGGLES
                lastToggle = msTicks;
            }
            break;

        case 3:                            //steady on
            GPIOA->ODR|= (1 << 5); //turns on sets to 1
            break;
    }
}

int main(void) {
    initializeGPIO();
    initializeSysTick();

    while (1) {
        checkButton();
        updateLEDPattern();
    }
}