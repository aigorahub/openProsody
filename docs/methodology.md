# Design a defensible voice study

Pair identical words when the question is about delivery. For recording
effects, keep the dry performance fixed. Record the expected label
independently of the model's judgment. For neutral controls, report the
mark rate separately from labeled accuracy.

Use the speaker group as the independent unit. For mixed clips, exclude
every overlapping speaker from training when that clip is in the test
fold. Tune transfer models on the source group only. Report the results
on target voices and on target voices absent from training. The
ungrouped split is a leakage diagnostic.

Keep raw and calibrated scores separate. Average contrasts within each
voice and use voice-level swaps for a paired test. For 20 voices or
fewer, enumerate signs exactly. The two-sided no-ties bound is
`2 / 2^n`; equal statistics can raise the smallest attainable p-value.
Above 20 voices, report the seed and draw count. Report the number of
voices, clips, and pairs. Note the number of comparisons and report
confounding checks within engines and conditions.

Use the original speech for the clean heard-word check. Interpret a
degraded transcript independently and keep the clip in the test when
degradation changes the heard words. Report pitch and intensity as
signal measures with defined units. Microphone gain affects intensity.

Sousa and colleagues report human acoustic results in Table 2. Use the
values as reference context for the measurements.
[Food Research International, Table 2](https://doi.org/10.1016/j.foodres.2026.119483)
