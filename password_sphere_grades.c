#include <stdio.h>
#include <string.h>
#include <ctype.h>

int main() {
    //task 1
    char password[100];
    int valid;
    int has_num;
    int has_special;
    int i, j;

    do {
        printf("Enter a password: ");
        scanf("%s",password);

        valid = 1;
        has_num = 0;
        has_special = 0;

        if (strlen(password)< 8) {
            valid= 0;
        }

        if (!isupper(password[0])) {
            valid =0;
        }

        for (i = 0; password[i] != '\0'; i++) {
            if(isdigit(password[i])) {
                has_num = 1;
            }
            if (password[i]=='?' ||password[i] == '_' ||
                password[i]=='$'|| password[i] == '!') {
                has_special=1;
            }
        }

        if (!has_num ||!has_special) {
            valid = 0;
        }

        if (valid) {
            printf("Valid password!\n");
        } else {
            printf("Invalid password. Try again.\n");
        }

    } while (!valid);

   //task 2
    double pi = 3.14159265358979323846;
    double radius[4];
    double sphere_volume;
    double circle_area;

    for (i = 0; i < 4;i++) {
        printf("Enter radius %d: ", i + 1);
        scanf("%lf", &radius[i]);
    }

    for (i = 0; i < 4; i++) {
        sphere_volume = (4.0 / 3.0)*pi*radius[i]*radius[i]*radius[i];
        circle_area =pi*radius[i]*radius[i];

        printf("\nRadius: %.2f\n", radius[i]);
        printf("Sphere volume: %.2f\n", sphere_volume);
        printf("Circle area: %.2f\n", circle_area);
			  
    }
		printf("\n");

   //task 3
		printf("TASK 3\n");
    int grades[3][7] = {
        {80, 99, 100, 60, 90, 74, 88},
        {100, 88, 75, 70, 61, 55, 89},
        {55, 76, 50, 80, 88, 100, 100}
    };

    int sum;
    int countA = 0,countB=0,countC=0,countD=0,countF=0;
    double average;

    for (i =0;i<3; i++) {
        sum = 0;

        for (j =0;j<7;j++) {
            sum += grades[i][j];

            if (grades[i][j] >= 90) {
                countA++;
            } else if (grades[i][j]>= 80) {
                countB++;
            } else if (grades[i][j]>= 70) {
                countC++;
            } else if (grades[i][j]>= 60) {
                countD++;
            } else {
                countF++;
            }
        }

        average = (double)sum / 7;
        printf("Section %d average: %.2f\n", i + 1, average);
    }

    printf("\nGrade Counts:\n");
    printf("A: %d\n",countA);
    printf("B: %d\n",countB);
    printf("C: %d\n",countC);
    printf("D: %d\n",countD);
    printf("F: %d\n",countF);

    return 0;
}