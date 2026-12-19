#include <stdio.h>
#include <string.h>
#include <ctype.h>
#include <stdlib.h>
#define MAX_LENGTH 100
#define PI 3.14159265f
// Function to flush ITM buffers
	void flushITM(void) {
	fflush(stdout);
	fflush(stderr);
	}
// Function to read a character from ITM and echo it back
	int readCharITM(void) {
	int c = getchar();
	if (c != EOF && c != '\n' && c != '\r') {
		putchar(c); // Echo the character
	}
	flushITM();
	return c;
	}
// Function to read a string from ITM with a maximum length
	void readStringITM(char* str, int maxLen) {
	int i = 0;
	int c;
	printf("Start typing (press Enter when done):\n");
	flushITM();
	while (i < maxLen - 1) {
		c = readCharITM();
			if (c == '\n' || c == '\r' || c == EOF) {
				break;
			}
		str[i++] = (char)c;
	}
	str[i] = '\0';
	printf("\n");
	flushITM();
}
// Function to process the string based on the user's option
	void processString(int option, char* str) {
// Implement string processing logic based on the selected option
		if (option ==1){
		//	str=str.toupper();
			for (int i = 0; str[i] != '\0'; i++) {
            str[i] = (char)toupper(str[i]);
        }
        printf("Capitalized String: %s\n", str);
        flushITM();
			
		}
		else if (option ==2){
			//printf("The number of letters in this string: %d", strlen(str));
			int count =0;
			for(int i =0;str[i]!='\0';i++){
				if(isalpha(str[i])){
					count++;
				}
			}
			printf("The number of letters in this string: %d\n", count);
			flushITM();
		}
		else if (option ==3){
		//	str=str.tolower();
			for (int i = 0; str[i] != '\0'; i++) {
            str[i] = (char)tolower(str[i]);
        }
        printf("Lowercase String: %s\n", str);
				flushITM();
		}
		else if (option ==4){
			printf("Enter the new string:\n");
      flushITM();
      readStringITM(str, MAX_LENGTH);
      printf("New String: %s\n", str);
      flushITM();			
		}
		else{
			printf("invalid, please enter 1-5\n");
			flushITM();
		}
// Remember to use flushITM() after printf statements
	}
// Function to read menu option from ITM
	int readOptionITM(void) {
	char optionStr[10] = {0};
	int i = 0, c;
	printf("Enter option (1-5): \n");
	flushITM();
	while (i < 9) {
	c =readCharITM();
		if (c == '\n' || c == '\r' || c == EOF) {
			break;
		}
	optionStr[i++] = (char)c;
	}
	optionStr[i]= '\0';
	flushITM();
	return atoi(optionStr);
	}
	
	

	
	int main() {
	char str[MAX_LENGTH];
	int option;
	printf("Enter a string:\n");
	flushITM();
	readStringITM(str, MAX_LENGTH);
	do {
	// Display menu
		printf("Menu:\n");
		printf("1. Capital all letters\n");
		printf("2. Count number of letters\n");
		printf("3. Lowercase all letters\n");
		printf("4. Replace String\n");
		printf("5. Exit\n");
		flushITM();
		
	// Use readOptionITM() to get user's choice
		//printf("Enter option (1-5): \n");
		option = readOptionITM();
		printf("You selected option: %d\n", option);
		flushITM();
			
	// Call processString() if option is not exit
		if(option!=5){
			processString(option,str);
		}
	}
		while(option!=5);
		printf("Thank you, see you next time!\n");
		flushITM();
	// Remember to use flushITM() after printf statements

	//TASK 2
	//______________________________________________________
	char buf[MAX_LENGTH];
	float radius, result;
	int choice;

	printf("\nTask 2\n");
	printf("Enter radius:\n");
	flushITM();
	do {
		readStringITM(buf, MAX_LENGTH);
	} while (buf[0] == '\0');   // skip leftover newline
	radius = (float)atof(buf);
	printf("You entered radius: %.2f\n", radius);
	flushITM();

	printf("Choose calculation:\n");
	printf("1. Volume of sphere\n");
	printf("2. Area of circle\n");
	printf("Enter choice (1 or 2):\n");
	flushITM();
	do {
		readStringITM(buf, MAX_LENGTH);
	} while (buf[0] == '\0');
	choice = atoi(buf);
	printf("You selected choice: %d\n", choice);
	flushITM();

	if (choice == 1) {
		result = (4.0f / 3.0f) * PI * radius * radius * radius;
		printf("Volume of sphere with r %.2f: %.2f\n", radius, result);
	}
	else if (choice == 2) {
		result = PI * radius * radius;
		printf("Area of circle with r %.2f: %.2f\n", radius, result);
	}
	else {
		printf("Invalid choice. Please enter 1 or 2.\n");
	}
	flushITM();

	return 0;
	}