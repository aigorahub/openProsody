# Design a defensible voice study

Pair identical words when your question is about vocal delivery, and keep
the dry performance fixed when you are testing recording effects. Record
each expected label independently of the model's judgment, and report
neutral control mark rates separately from labeled accuracy.

Treat the speaker group as the independent statistical unit. On mixed
clips, exclude every overlapping speaker from training whenever that clip
is in the test fold. Tune dialect or condition transfer models on the
source group only, then report results on target voices overall and on
target voices absent from training. Keep the ungrouped split strictly as
a leakage diagnostic.

Report raw and calibrated scores separately. Average contrasts within
each voice and permute signs at the voice level: exact sign enumeration
runs through 20 voices (with a two-sided no-ties lower bound of
`2 / 2^n`, which ties can raise), and larger groups report the random
seed and draw count. Alongside every test, report the number of voices,
clips, pairs, and comparisons, together with within-engine and
within-condition confounding checks.

Run the clean heard-word check on the original speech rather than the
degraded clip. Interpret a degraded transcript separately, and keep
degraded clips in the evaluation even when noise alters the recognized
words. Report pitch and intensity as physical signal measurements with
stated units, noting that microphone gain changes intensity.

Sousa and colleagues report published human acoustic values in Table 2;
use those numbers as reference context for your measurements.
[Food Research International, Table 2](https://doi.org/10.1016/j.foodres.2026.119483)
