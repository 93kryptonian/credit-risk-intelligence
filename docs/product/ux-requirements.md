# UI and UX requirements

Status: design requirements for Batch 3 (frontend), written 2026-12-11.
Nothing here is implemented. These are design assumptions: no user research
has been done, and none is claimed. They are refined when screens exist and
can be tried.

The product is a practical credit-analysis tool for credit analysts
([product-requirements.md](product-requirements.md)). It should feel like
financial software a professional would use, not like a model dashboard.

## 1. Principles

1. **Task first.** Every screen answers a question the analyst has at that
   moment: what do I review next, how risky is this, why, what do I record.
2. **Plain language.** No ML vocabulary on analyst screens. Technical detail
   is available, but in the model information area.
3. **Show the evidence next to the number.** An estimate always comes with
   the factors behind it and the caveat that limits it.
4. **One status language.** The same words and colours mean the same thing
   on every screen.
5. **The analyst decides.** Nothing on screen looks like an automatic
   decision. System suggestions are labelled as suggestions.
6. **Calm density.** Readable tables, restrained charts, no widget wall.

## 2. Terminology

| Internal term | Analyst-facing wording | Notes |
|---|---|---|
| Probability of default (PD) | **Estimated chance of default**, for example "8%" | Add the context line: "Based on how similar historical loans performed. An estimate, not a prediction for this person." |
| Calibrated PD | (not shown) | |
| Scorecard score, points | **Credit score** for the scorecard total; **points** for factor contributions | Higher score means lower estimated risk. Say so once on the screen |
| SHAP value, contribution | **Effect on the estimate**; factors **raising** or **lowering** the estimate | |
| Champion model | **Primary assessment** | |
| Challenger model | **Second opinion** | Shows its own estimate and factors |
| Risk band A–E | **Very low, Low, Moderate, Elevated, High** risk | Cut points are configuration and illustrative |
| Reason code | **Key risk factor**, with its code (for example R03) beside it | Codes are stable references for records |
| Model disagreement flag | "The two assessments differ noticeably" | |
| Thin file | "Little credit history available" | |
| Data completeness | "Information provided: 86%" | |
| Override | **Departing from the suggestion** | Requires a written justification |
| Feature contract, manifest digest, calibration, ECE, AUC | Model information area only | Never on analyst screens |

## 3. Navigation and layout

- Left navigation: Dashboard, Applications, Review queue, Portfolio.
  Model information sits under a secondary "About the models" entry. The
  administrator also sees Users.
- A global search by application reference.
- Consistent page layout: title and key actions at the top, filters under
  them, content below. Detail pages use a summary header (reference, status,
  risk, estimate) that stays visible while scrolling.
- Desktop first, usable at tablet and phone widths: tables collapse to
  cards, side-by-side panels stack.

## 4. Status and risk semantics

| Concept | Values | Presentation |
|---|---|---|
| Application status | Submitted, Scored, Awaiting review, In review, Recommendation recorded, Information requested, Scoring failed | A badge with text; colour is secondary |
| Risk band | Very low to High | A badge with text and an ordered colour scale; the label is always present |
| Review flags | Little credit history, Assessments differ, Information incomplete | Icon with text; same meaning everywhere |
| System suggestion | Approve, Refer, Decline | Labelled "Suggestion", visually lighter than the analyst's recommendation |
| Analyst recommendation | Approve, Decline, Request more information | The prominent, recorded outcome |

Colour never carries meaning alone: every colour has a label, an icon or a
position (NFR-10).

## 5. Screens

### 5.1 Dashboard

Purpose: start the day. Content: applications awaiting review and how long
the oldest has waited; applications received over a recent period; risk
distribution of applications; a small set of portfolio indicators. Each tile
links to the filtered list behind it. No more than a handful of charts.

### 5.2 Applications

Purpose: find and track applications. A table with reference, applicant
reference, requested amount, status, risk, estimate, flags, analyst and date.
Search, filters (status, risk, flag, date range, analyst) and sorting. The
filter state stays in the URL so a view can be shared and returned to.

### 5.3 Application detail

Purpose: understand one application. Header with reference, status, risk and
estimate. Tabs or sections: **Overview** (applicant, loan, information
provided, assessment summary), **Risk assessment** (below), **History**
(assessments, notes, recommendations, overrides with user and time).
Applicant data uses clear groups (loan, income and employment, household,
credit history), with missing values shown as "Not provided", never as zero.

### 5.4 Risk assessment

Purpose: understand why. Content, in this order:

1. **The estimate**: the estimated chance of default, the risk band and the
   credit score, with the context line from the terminology table.
2. **Key risk factors**: the reason codes, each with its plain-language text
   and the applicant's value.
3. **What raises and lowers the estimate**: a diverging bar chart of the main
   factors for this application, factors that raise the estimate on one side
   and those that lower it on the other, with a typical-applicant baseline
   named in words. Factors are sorted by effect. The full breakdown (adding up
   to the score) is available from the detail control and **includes every
   factor**. A factor that is not allowed to be a reason (decision D3, for
   example age) is shown like any other and carries the label "Not used as a
   reason", with an explanation on demand ("This factor influences the model
   but is not offered as a reason for the estimate."). It is never silently
   omitted or reworded.
4. **Second opinion**: the second model's estimate and its own factors, with
   a note when the two differ noticeably.
5. **Caveats**: little history, missing information, values outside the range
   seen in training, and the standing note that the estimate comes from
   historical loans.

Technical explanations (units, baselines, method) appear in a "How is this
calculated?" panel, not in the main reading flow.

### 5.5 Analyst workbench (review queue and recommendation)

Purpose: work through applications. **Queue**: applications awaiting review in
priority order, each with risk, flags, waiting time and a one-line reason for
its position. **Working view**: the application's assessment beside a
recommendation panel: take the application, write notes, choose Approve,
Decline or Request more information, and submit. When the choice departs from
the suggestion, the panel asks for a reason from a short list and a written
justification before it can be submitted, and explains why. History is below.

### 5.6 Portfolio analytics

Purpose: understand the whole. Risk distribution; application trends over
time; segment analysis (information provided, income band, age band, contract
type); recommendation mix; override rate and reasons. Each chart has a plain
title that states the finding area, an axis label with units, and a text
alternative or table view. Model performance appears only as a summary of the
offline holdout evaluation, labelled as such.

### 5.7 About the models

Purpose: technical detail on demand. Per model version: purpose, training
data summary, method, offline holdout metrics with intervals, calibration
notes, limitations, and the model's identity (version, digest). Offline
metrics are labelled "measured on a historical dataset, not live
performance".

A **Limitations** section is always visible and says, in plain words:

- these models were trained on a public competition dataset and are **not
  validated for real lending decisions**;
- the primary assessment uses age and age-related information as inputs; they
  are not offered as reasons, but they still influence the estimate;
- no fairness audit has been done;
- explanations describe the model, not causes in the applicant's life.

## 6. Forms, validation and feedback

- Forms group fields by topic and mark what is required. The application
  form is short: core fields an analyst would know, never the 186 raw model
  features. Credit history is attached by choosing a demonstration history
  profile on the form, which shows its summary in plain words and states that
  it is demonstration data ([decision D4](scope-and-roadmap.md#decisions)).
- Validation messages say what to change in plain words ("Annual income must
  be a positive number"), next to the field, and never expose internal field
  names or codes.
- Destructive or recorded actions (submitting a recommendation) show a
  confirmation that names what will be recorded.
- Saving shows success and failure feedback that persists long enough to read.

## 7. Empty, loading and failure states

Every data-driven screen defines all three:

| State | Behaviour |
|---|---|
| Loading | A skeleton in the shape of the content, not a blank page |
| Empty | Says why it is empty and what to do next ("No applications are waiting for review") |
| Failure | Says what failed in plain words, offers a retry, keeps the rest of the screen usable; scoring failures also show on the application's status |

## 8. Accessibility and responsiveness

- Contrast and keyboard operation meet WCAG 2.1 AA as the reference.
- Every chart has a table or text alternative.
- Focus order follows reading order; dialogs trap and restore focus.
- Layouts are checked at phone, tablet and desktop widths.

## 9. Do and do not

| Do | Do not |
|---|---|
| Say "estimated chance of default" | Show "PD", "log-odds" or "SHAP" on analyst screens |
| Show who recorded what, and when | Show an approval or decline the system made alone |
| Label suggestions, offline metrics and illustrative values | Present offline metrics as live performance or illustrative figures as business impact |
| Show "Not provided" for missing data | Show missing data as zero |
| Explain a factor in neutral words | Imply a cause ("because of your age") or use a protected attribute as a reason |
