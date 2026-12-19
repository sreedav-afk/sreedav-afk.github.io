#include <stdio.h>

int main() 
{
    int n;

      printf("Enter number of values: ");
    scanf("%d", &n);

    int original[n];
    int newarray[n];

    printf("Enter numbers:\n");
    for (int i = 0; i < n; i++) {
        scanf("%d", &original[i]);
    }

    for (int i = 0; i < n; i++) {
        newarray[i] = original[i];
    }

    printf("\nCopied values: ");
    for (int i = 0; i < n; i++) {
        printf("%d ", newarray[i]);
    }
    printf("\n");

    while(1);
    return 0;
}

