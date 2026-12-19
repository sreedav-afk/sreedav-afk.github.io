#include <stdio.h>

int main() {
//TASK 1


    int num, sum = 0;

    do {
        printf("Enter a positive number (1-10): ");
        scanf("%d", &num);
        if (num <= 0|| num> 10) {
            printf("Invalid number. Please try again.\n");
        }
    } while (num<= 0||num> 10);

    //loop for sum
    for (int i = 0; i <= num; i++) {
        sum += i;
    }
    printf("Sum of 0 to %d = %d\n", num, sum);

    // Multiplication table for the number (1 to 10)
    printf("Multiplication table for %d:\n", num);
    for (int i = 1; i <= 10; i++) {
        printf("%d x %d = %d\n", num, i, num* i);
    }

    

//TASK 2
#define PIN 6457
#define INITIAL_BALANCE 5000
#define MAX_WITHDRAWALS 3
#define MAX_DEPOSIT 3000


    int entered_pin, choice;
    int withdrawals = 0;
    float balance = INITIAL_BALANCE;
    float amount;

    //loop for asking pin
    do {
        printf("Enter PIN: ");
        scanf("%d", &entered_pin);
        if (entered_pin != PIN) {
            printf("Incorrect pin. Try again.\n");
        }
    } while (entered_pin!= PIN);

    //run til quit
    do {
        printf("ATM Menu\n");
        printf("1. Withdraw\n");
        printf("2. Deposit\n");
        printf("3. Quit\n");
        printf("Choose an option: ");
        scanf("%d", &choice);

        switch (choice) {
            case 1:
                if (withdrawals >= MAX_WITHDRAWALS) {
                    printf("Withdrawal limit reached (3 per session).\n");
                    break;
                }
                printf("Enter amount to withdraw: $");
                scanf("%f", &amount);
                if (amount <= 0) {
                    printf("Invalid amount.\n");
                } else if (amount> balance) {
                    printf("Insufficient funds. Balance: $%.2f\n", balance);
                } else {
                    balance -= amount;
                    withdrawals++;
                    printf("Withdrew $%.2f. New balance: $%.2f\n", amount, balance);
                }
                break;

            case 2:
                printf("Enter amount to deposit: $");
                scanf("%f", &amount);
                if (amount <= 0) {
                    printf("Invalid amount.\n");
                } else if (amount > MAX_DEPOSIT) {
                    printf("Deposit limit is $%d per transaction.\n", MAX_DEPOSIT);
                } else {
                    balance += amount;
                    printf("Deposited $%.2f. New balance: $%.2f\n", amount, balance);
                }
                break;

            case 3:
                printf("Thank you. Goodbye!\n");
                break;

            default:
                printf("Invalid option. Try again.\n");
        }
    } while (choice != 3);

    return 0;
}