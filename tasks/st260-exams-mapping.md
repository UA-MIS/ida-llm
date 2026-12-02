# ST 260 tests → benchmark families: what was mapped, and what could not be

This note records how the four ST 260 (Statistical Data Analysis) tests were
translated into the four `st260-*` task families, so that a reader of those
results knows what the numbers are anchored to. It is written at the level of
concepts and counts, like the OM 300 note (`tasks/om300-exams-mapping.md`).

**It deliberately contains no test item, option, scenario, number or answer
key**, and no course asset is committed anywhere in this repository. Why, in §5.

---

## 1. The instruments

Three in-term tests and a cumulative final, delivered through the university's
LMS. Each test is assembled from question pools: every slot draws one item at
random from a small pool of variants of the same skill, and most calculated
items regenerate their numbers per student. Students may use a spreadsheet and a
formula sheet. The course itself is organised into twenty class sessions, each
with its own quiz pool, and the content folders and pool names tie each test to
a block of sessions:

| test | class sessions | scored slots | calculated | coded verdict* | forced-choice / matching / true-false |
|---|---|---|---|---|---|
| Test 1 | 2–7 | 20 | 14 | 3 | 3 |
| Test 2 | 8–14 | 30 | 23 | 1 | 6 |
| Test 3 | 15–19 | 25 | 20 | 0 | 5 |
| Final | cumulative | 45 | 35 | 2 | 8 |

\* A *coded verdict* is a calculated-type slot whose answer is an option number
(for example 1, 2 or 3) typed into a numeric box. The families keep that form
where the course uses it.

The final is not a separate body of content: its first 25 slots draw from the
same pools as Test 3, and its other 20 revisit Tests 1 and 2 (descriptive
statistics, probability, discrete and continuous distributions, the Central
Limit Theorem). Honour-pledge and agreement slots are not counted above.

Session 20 (correlation and regression) has its own quiz pool, but its skills
are examined on Test 3 and the final through the correlation, covariance and
fitted-line slots, so it maps to the Test 3 family.

---

## 2. The families

One family per test, one directory each, ids prefixed with the directory name.
All four are `verifiable` (an exact or numeric scorer) and synthetic: every
scenario, number and distractor was written for this repository.

| family | rungs | samples | what it covers |
|---|---|---|---|
| `st260-test1-data-probability` | 6 | 48 | data types, skew and summary-measure concepts; counts, proportions and lookup classification; weighted mean, mode, median and percentile position; quartiles, outlier fences, box plots and standard deviation; simple, conditional and set-theory probability; joint, marginal, union and conditional probability and independence from a two-way table |
| `st260-test2-distributions-clt` | 6 | 53 | distribution and CLT concepts; discrete probability tables (probabilities, expected value, variance, SD); binomial probabilities and moments; uniform and exponential probabilities and expected counts; z-scores, normal probabilities and inverse-normal cutoffs; standard errors and CLT intervals and probabilities |
| `st260-test3-inference-regression` | 5 | 45 | hypothesis-testing, interval and correlation concepts; z margins of error and confidence bounds; t intervals from summaries and raw data; critical values, test statistics, p-values and decisions; covariance, correlation, least-squares line and residuals |
| `st260-final-cumulative` | 8 | 56 | cumulative concept sweep; descriptive statistics; probability; discrete and binomial; continuous models; standard errors and confidence intervals; z tests; correlation and regression |

202 samples in all.

---

## 3. How the test content was mapped

By content area. Every family item keeps the skill a test slot measures and has
its scenario, numbers and wording authored fresh.

| content area | appears on | family rung |
|---|---|---|
| data types (nominal, ordinal, discrete and continuous columns) | 1, F | test1 l1, final l1 |
| frequency counts and proportions, lookup classification | 1 | test1 l2 |
| weighted mean, mode, median, percentile and median position | 1, F | test1 l3, final l2 |
| skew and what the mean and median guarantee | 1, F | test1 l1, final l1–l2 |
| quartiles, outliers, box plots, standard deviation | 1, F | test1 l4, final l2 |
| probability rules, sample spaces and set operations | 1, F | test1 l1/l5, final l3 |
| two-way tables, conditional probability, independence | 1, F | test1 l6, final l3 |
| discrete probability tables, expected value, variance, SD | 2, F | test2 l2, final l4 |
| binomial conditions, probabilities and moments | 2, F | test2 l1/l3, final l1/l4 |
| uniform, exponential and normal models; z-scores; inverse normal | 2, F | test2 l1/l4/l5, final l5 |
| CLT conditions, standard errors, sampling-distribution intervals | 2, F | test2 l1/l6, final l6 |
| confidence intervals with z (mean, proportion) and t (mean) | 3, F | test3 l2–l3, final l6 |
| critical values, test statistics, p-values, decisions, error types | 3, F | test3 l1/l4, final l1/l7 |
| covariance, correlation, fitted line, prediction and residual | 3, F | test3 l1/l5, final l8 |

The families are longer than the tests on purpose: each calculation skill is
given several parameterisations, including variants whose nearest wrong method
(the other tail, the population divisor, z in place of t, an off-by-one
boundary) lands well away from the key, so a score distinguishes the method from
a lucky rounding.

---

## 4. Outcome tagging

Results are filed by programme outcome (`curriculum/slo.yaml`), and the map
marks ST 260 against SLO1 (R), SLO2 (A), SLO6 (R) and SLO9 (I).

* Calculation rungs, including coded verdicts derived from data, are tagged
  **SLO2**.
* Forced-choice concept rungs (rung 1 of every family) are tagged **SLO9**.
* **Nothing is tagged SLO1 or SLO6.** Every slot on all four tests is
  recognition or calculation; none asks for an open-ended appraisal or an
  ethical judgement. Those cells read "not measured yet" for ST 260 rather than
  being padded with a synthetic extension, as with OM 300.

The class page reads its units from `curriculum/units.yaml`: four units, one
per test, each mapped to exactly its own family. Unit 4 is titled "Cumulative
final". Because the final revisits Tests 1–3 the overlap is real and harmless:
a family belongs to one unit only, so no result row appears under two headings.

---

## 5. Why nothing here is copied from the tests

The test and quiz pools are the instructor's assessment instruments. They are
neither published nor ours to republish, and a benchmark that carried them would
also leak into model training data. The instructor agreed to the material being
used to build the benchmark; the families keep the *skill* a slot measures and
nothing else.

* Scenarios, names, quantities and answer options were written fresh. No
  company, product or setting used by a pool item is reused.
* Every item that needs a reference constant (a normal probability, a z or t
  critical value) prints the constant in the prompt, because a benchmark should
  test the method rather than recall of a table or a spreadsheet function.
* Each prompt states its answer format (a letter, an option number, or a number
  rounded a stated way) and each scorer takes the last line.
* Before merge the committed files were compared with the pool and test texts:
  word eight-gram overlap, distinctive phrases and named entities, and the
  numeric constants that appear in pool items. Matches beyond generic
  statistical vocabulary were rewritten.

---

## 6. Known limits

* **Spreadsheet work.** Many slots ask the student to load a data file, repair
  missing rows and compute in a spreadsheet. A benchmark item cannot ship a
  file, so the data are given inline (short lists and small tables) and the item
  asks for the number the spreadsheet would produce. What is measured is the
  statistic, not spreadsheet operation.
* **Figures.** Box-plot slots show a picture. They were re-expressed as a
  described plot (whisker ends, box edges, plotted points).
* **Matching and select-all slots.** Matching and multiple-answer slots became
  one forced-choice item per pairing or classification.
* **Reference values instead of software.** Normal and t probabilities and
  quantiles are printed in each prompt, and keys are computed from the printed
  values. Tolerances are set so a model that uses unrounded values still passes.
* **Convention pinning.** Where conventions differ (the quartile position rule,
  the percentile-rank formula, sample versus population divisors), the prompt
  pins the one used. An item that left it open would score the model's guess.
* **Instructor key not consulted for letters.** Keys were derived from the
  content, computed in code and checked by an independent blind solve, not
  copied from the course's key.
* **No SLO1 or SLO6 evidence** for ST 260, as in §4.
