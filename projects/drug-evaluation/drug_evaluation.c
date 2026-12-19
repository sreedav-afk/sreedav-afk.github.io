#include <string.h>
#include "drug_evaluation.h"
void populateDrugs(Drug drugs[])
{
    int i;
    Drug table[numdrugs] = {
        { "UN001",  30, 1, 0 },
        { "UN2134", 25, 1, 1 },
        { "UN009",  30, 0, 0 },
        { "UN3453", 35, 1, 1 }
    };

    //copy table
    for (i = 0; i < numdrugs; i++) {
        drugs[i] = table[i];
    }
}

int evaluateDrug(Drug drug)
{
    if (drug.dose > doselimit && drug.reaction == 1) {
        return reject;
    }
    if (drug.reaction == 1 && drug.booster == 1) {
        return reject;
    }
    return accept;
}