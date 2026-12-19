#ifndef DRUG_EVALUATION_H
#define DRUG_EVALUATION_H
#define numdrugs 4
#define maxlen 10
#define doselimit 30
#define reject 1
#define accept 0

typedef struct {
    char id[maxlen];
    int dose;
    int reaction;   
    int booster;    
} Drug;

void populateDrugs(Drug drugs[]);
int evaluateDrug(Drug drug);

#endif