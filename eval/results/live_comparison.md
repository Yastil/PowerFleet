# Routed run versus fixed-model baselines (live, measured)

Each cell is: answer verdict, estimated cost. Costs use published prices and the token counts each run reported. The routed run includes its Decisions calls; forced runs make none.

| Case | live | live_forced-gpt-6-luna | live_forced-gpt-6.1-terra | live_forced-gpt-6.2-sol | live_forced-gpt-6.2-astra |
|---|---|---|---|---|---|
| Q1 | PASS, $0.00436 (gpt-6.1-terra) | PASS, $0.00052 | PASS, $0.00124 | PASS, $0.00696 | PASS, $0.03427 |
| Q2 | PASS, $0.00018 (gpt-6-luna) | PASS, $0.00017 | PASS, $0.00160 | PASS, $0.00492 | PASS, $0.02071 |
| Q3 | PASS, $0.00046 (gpt-6-luna) | PASS, $0.00040 | PASS, $0.00298 | PASS, $0.01033 | PASS, $0.03890 |
| Q4 | PASS, $0.00009 (gpt-6-luna) | PASS, $0.00014 | PASS, $0.00131 | PASS, $0.00427 | PASS, $0.01708 |
| Q5 | PASS, $0.00834 (gpt-6.2-sol) | PASS, $0.00050 | PASS, $0.00353 | PASS, $0.00787 | PASS, $0.04197 |
| Q6 | PASS, $0.00765 (gpt-6.2-sol) | PASS, $0.00042 | PASS, $0.00333 | PASS, $0.00774 | PASS, $0.04045 |
| Q7 | PASS, $0.00084 (gpt-6-luna) | PASS, $0.00080 | PASS, $0.00632 | PASS, $0.01382 | PASS, $0.05299 |
| Q8 | PASS, $0.00322 (gpt-6.1-terra) | PASS, $0.00023 | PASS, $0.00223 | PASS, $0.00932 | PASS, $0.03807 |
| Q9 | PASS, $0.00008 (gpt-6-luna) | PASS, $0.00014 | PASS, $0.00128 | PASS, $0.00421 | PASS, $0.01682 |
| Q10 | PASS, $0.01678 (gpt-6.2-sol) | PASS, $0.00098 | PASS, $0.00857 | PASS, $0.01648 | PASS, $0.06794 |
| E1 | PASS, $0.00011 (gpt-6-luna) | PASS, $0.00017 | PASS, $0.00155 | PASS, $0.00504 | PASS, $0.01990 |
| E2 | PASS, $0.00023 (gpt-6-luna) | PASS, $0.00027 | PASS, $0.00234 | PASS, $0.00776 | PASS, $0.02951 |
| E3 | PASS, $0.00009 (gpt-6-luna) | PASS, $0.00014 | PASS, $0.00165 | PASS, $0.00483 | PASS, $0.01920 |
| E4 | PASS, $0.00787 (gpt-6.2-sol) | PASS, $0.00039 | PASS, $0.00347 | PASS, $0.00736 | PASS, $0.03571 |
| E5 | PASS, $0.00025 (gpt-6-luna) | PASS, $0.00037 | PASS, $0.00282 | PASS, $0.00927 | PASS, $0.03721 |
| E6 | PASS, $0.00048 (gpt-6-luna) | PASS, $0.00046 | PASS, $0.00454 | PASS, $0.00849 | PASS, $0.03434 |
| E7 | PASS, $0.00726 (gpt-6.2-sol) | PASS, $0.00041 | PASS, $0.00314 | PASS, $0.00737 | PASS, $0.03912 |
| E8 | PASS, $0.00008 (gpt-6-luna) | PASS, $0.00014 | PASS, $0.00128 | PASS, $0.00421 | PASS, $0.01682 |
| E9 | PASS, $0.00038 (gpt-6-luna) | PASS, $0.00036 | PASS, $0.00243 | PASS, $0.00532 | PASS, $0.01873 |
| E10 | PASS, $0.00001 (None) | PASS, $0.00016 | PASS, $0.00141 | PASS, $0.00457 | PASS, $0.01836 |
| **Total** | 20 PASS / 0 REVIEW / 0 FAIL / 0 ERROR, $0.05877 | 20 PASS / 0 REVIEW / 0 FAIL / 0 ERROR, $0.00717 | 20 PASS / 0 REVIEW / 0 FAIL / 0 ERROR, $0.05700 | 20 PASS / 0 REVIEW / 0 FAIL / 0 ERROR, $0.15012 | 20 PASS / 0 REVIEW / 0 FAIL / 0 ERROR, $0.63810 |
