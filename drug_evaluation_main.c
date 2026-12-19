#include <stdio.h>
#include "drug_evaluation.h"

int main(void)
{
    Drug drugs[numdrugs];
    int i;
    int result;

    populateDrugs(drugs);

    printf("Drug Evaluation Results:\n");

    for (i = 0; i < numdrugs; i++) {
        result = evaluateDrug(drugs[i]);

        printf("%s: ", drugs[i].id);

        if (result == accept) {
            printf("Accepted\n");
        } else {
            printf("Rejected\n");
        }
    }

    while (1) { }
}