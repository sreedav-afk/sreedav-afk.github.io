#include <stdio.h>
#include <string.h>

int main(){
	
	
	//CODE 1
	int a = 256;
	float b =14.96;
	char c[] = "Launchpad";
	
	
	printf("Practice using printf()\n");
	printf("ESET %d\n", a);
	printf("C coding. %.2f weeks to go.\n", b);
	for (int i=0;i<=8;i++){
		printf("%c", c[i]);
	}
	printf("\n");
	printf("%8s\n", "!");
	
	
	//CODE 2
	char first_initial, last_initial;
	int favorite_number;
	float decimal_number;
	
	printf("Enter your first initial: ");
	scanf(" %c", &first_initial);
	printf("You entered: %c\n", first_initial);
	
	printf("Enter your last initial: ");
	scanf(" %c", &last_initial);
	printf("You entered: %c\n", last_initial);
	
	printf("Enter your favorite number: ");
	scanf("%d", &favorite_number);
	printf("You entered: %d\n", favorite_number);
	
	printf("Enter a decimal number: ");
	scanf("%f", &decimal_number);
	printf("You entered: %.2f\n", decimal_number);
	
	printf("Final output:\n%c. %c.\n%d\n%.2f\n", first_initial, last_initial, favorite_number, decimal_number);
	
	
	//CODE 3
	char fn[60];
	char ln[60];
	int age;
	
	printf("Enter your first name:");
	scanf("%s", fn);
	printf("You entered:");
	for (int i=0; i<strlen(fn);i++){
		printf("%c", fn[i]);
	}
	
	printf("\n");
	
	printf("Enter your last name:");
	scanf("%s", ln);
	printf("You entered:");
	for (int i=0; i<strlen(ln);i++){
		printf("%c", ln[i]);
	}
	printf("\n");
	
	printf("Enter your age:");
	scanf("%d", &age);
	printf("You entered: %d\n", age);
	
	printf("Original information\n");
	printf("Name: %s %s\n", fn, ln);
	printf("Age: %d\n", age);
	
	strcpy(fn, "John");
	strcpy(ln, "Doe");
	age = 99;
	
	printf("Updated information\n");
	printf("Name: %s %s\n", fn, ln);
	printf("Age: %d\n", age);
	
	
	while(1);
	return 0;
}