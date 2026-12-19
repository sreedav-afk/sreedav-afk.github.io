#include <stdio.h>
#include <string.h>
int main(){
	
	//TASK 1
	
	char menuchoice;
	char combo;
	double sum=0;
	int quantity;
	printf("Enter your menu item\n");
	printf("A for Hamburger, B for Pizza, C for Chicken Strips\n");
	scanf(" %c", &menuchoice);
	
	printf("Make it a combo?\n");
	printf("Y for yes, N for no\n");
	scanf(" %c", &combo);
	
	printf("Enter quantity\n");
	scanf(" %d", &quantity);
	printf("You entered, %c, %c, %d\n", menuchoice, combo, quantity);
	
	if(menuchoice=='A'){
		if(combo=='Y'){
			sum+=8.99;
		}
		else if(combo=='N'){
			sum+=6.99;
		}
		
	}
	
	else if(menuchoice=='B'){
		if(combo=='Y'){
			sum+=5.99;
		}
		else if(combo=='N'){
			sum+=3.99;
		}
		
	}
	
	else if(menuchoice=='C'){
		if(combo=='Y'){
			sum+=7.99;
		}
		else if(combo=='N'){
			sum+=5.99;
		}
		
	}
	else {
    printf("Invalid menu choice\n");
    return 1;
	}
	
	sum =sum*quantity;
	sum=sum*1.0825;
	
	printf("Your total is: $%.2f\n", sum);
	
	
	//TASK 2

    char loginname[20];
    char password[20];

    printf("Enter login name: ");
    scanf("%s", loginname);

    printf("Enter password: ");
    scanf("%s", password);

    if (strcmp(loginname, "Admin") == 0&& strcmp(password, "PASS") == 0) {
        printf("Login Complete\n");
    }
    else {
        if (strcmp(loginname, "Admin") != 0) {
            printf("Incorrect username\n");
        }

        if (strcmp(password, "PASS") != 0) {
            printf("Incorrect password\n");
        }
    }


//TASK 3


    int SBP,DBP,PP;
    float MAP;

    printf("Enter systolic blood pressure: ");
    scanf("%d",&SBP);

    printf("You entered SBP: %d mmHg\n",SBP);

    printf("Enter diastolic blood pressure: ");
    scanf("%d", &DBP);

    printf("You entered DBP: %d mmHg\n", DBP);

    PP = SBP-DBP;
    MAP = (2.0*DBP +SBP)/3.0;

    printf("Pulse Pressure (PP): %d mmHg\n", PP);
    printf("Mean Arterial Pressure (MAP): %.2f mmHg\n", MAP);

    if (SBP > 180|| DBP >120) {
        printf("Blood Pressure Category: Crisis\n");
    }
    else if (SBP >= 140 ||DBP >= 90) {
        printf("Blood Pressure Category: Stage 2\n");
    }
    else if (SBP >=130 || DBP >= 80) {
        printf("Blood Pressure Category: Stage 1\n");
    }
    else if (SBP >= 120 &&DBP< 80) {
        printf("Blood Pressure Category: Elevated\n");
    }
    else {
        printf("Blood Pressure Category: Normal\n");
    }


	return 0;
}