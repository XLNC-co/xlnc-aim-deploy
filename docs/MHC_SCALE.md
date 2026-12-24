# About the Model of Hierarchical Complexity (MHC) scale

This page explains the scale that AIM Deploy scores on. It describes the scale in
XLNC's own words and points to the scholarly sources. It does not change how any
result is computed, and it does not make any result a level claim or a credential.

## What the scale is

The Model of Hierarchical Complexity was developed by Michael Lamport Commons and
colleagues, starting with Commons and Richards in the early 1980s. It scores how
complex a task is, and how complex a performance on that task is, by the way the
task's actions are organized, not by the subject matter. A task is at a higher
order when its actions are defined in terms of the actions of the next lower
order, organize those lower actions, and organize them in a way that is not
arbitrary. Each order is a whole number, and the model treats the orders as
discrete steps.

Sources:
- Commons, M. L., & Pekker, A. (2008). Presenting the formal theory of
  hierarchical complexity. World Futures, 64(5-7), 375-382.
  https://doi.org/10.1080/02604020802301204
- Commons, M. L., & Richards, F. A. (1984). A general model of stage theory.
  In M. L. Commons, F. A. Richards, & C. Armon (Eds.), Beyond formal operations
  (Vol. 1, pp. 120-140). Praeger.
- Commons, M. L., Miller, P. M., Goodheart, E. A., & Danaher-Gilpin, D. (2005).
  Hierarchical Complexity Scoring System (HCSS): How to score anything.
  Unpublished scoring manual, Dare Association.

The Model of Hierarchical Complexity is the work of its authors. XLNC is not
affiliated with them, and this page is XLNC's own summary.

## Level numbers and names

This repository uses the order numbering in which order 8 is Primary,
9 Concrete, 10 Abstract, 11 Formal, 12 Systematic and 13 Metasystematic.
Some scoring manuals show worked examples numbered one lower; check the
numbering before comparing a level here with a level in another source.

| Level | Name | In plain words |
| --- | --- | --- |
| L8 | Primary | Follows one chain of steps in order, such as counting a set of things, putting events in sequence, or using one simple rule to get from one fact to the next. |
| L9 | Concrete | Joins several such chains to get a practical job done, such as working a sum with many steps, planning an outing, or seeing a situation from another person's side. |
| L10 | Abstract | Forms general ideas that stand for many concrete cases, such as talking about honesty or a team in general rather than about one person or one game. |
| L11 | Formal | Links two general ideas in one line of reasoning, such as testing whether one factor brings about another or working out one unknown from what is given. |
| L12 | Systematic | Keeps several factors in view at once and shows how they act on each other, such as explaining how supply, demand and regulation together shape an industry. |
| L13 | Metasystematic | Treats whole systems as things to compare and reason about, such as weighing two legal frameworks against each other or asking whether a theory holds together. |

L13 appears in this repository only as a display boundary. No result is scored
at L13. This repository scores seat results at L8 to L12.

## Locations between orders

In MHC scoring, a location can fall between two whole orders. This repository
does not report a decimal stage-and-step location. A seat result
reports a location in logits on the scale of the Oct 25, 2026 linked
calibration, with its standard error and a range.

## Rating categories 0 to 8

Each rating that AIM Deploy scores is a whole number from 0 to 8. In the
Oct 25, 2026 calibration, the category stands for the MHC order that a judge
read in a text, so a higher category means the judge read more complex
organization in the text.

| Category | Order the judge read in the text |
| --- | --- |
| 0 | Order 5 (Nominal) or lower |
| 1 | Order 6 (Sentential) |
| 2 | Order 7 (Preoperational) |
| 3 | Order 8 (Primary) |
| 4 | Order 9 (Concrete) |
| 5 | Order 10 (Abstract) |
| 6 | Order 11 (Formal) |
| 7 | Order 12 (Systematic) |
| 8 | Order 13 (Metasystematic) or higher |

The two end categories are open: 0 holds every reading at order 5 or below, and
8 holds every reading at order 13 or above.

A category is one judge's reading of one text. It is not a level claim: a rating
of 6 does not mean the text is at L11. The scorer combines all the ratings, with
each judge's step values and seat severity, into one location in logits.

This repository publishes a built-in public MHC developmental-order rating
prompt for live judge calls. It does not publish the calibration items or the
exact prompt and settings the calibration judges used. Ratings scored from
held files must already be in these categories.

## How a seat result relates to the scale

- You name the level. An order names one level from 8 to 12, and the seats used
  are the seats of that level. The result repeats the level you named and makes
  no level claim.
- The ratings are categories from 0 to 8, as the calibration used them (see
  "Rating categories 0 to 8" above).
- The location is in logits. A higher location means the ratings place the text
  higher on the calibrated scale for that level. A logit is the unit of the
  Rasch model the scorer uses; it is not an MHC order.
- The range is the location plus or minus 2 standard errors. It is a range, not
  a bound, and the standard error leaves out known sources of uncertainty, so
  the true uncertainty can be larger. See [docs/CERTAINTY.md](CERTAINTY.md).
- A seat result does not say which MHC level a text reaches as a claim. The local
  app may show a Likely MHC Stage from the Oct 25 linked cuts as a display-only
  indicator, labeled display only. It is not a level claim. Held claims remain
  L10 and L11 only; L12 is not covered.

## Limits that stay in place

Mode 1 results stay held. Level claims stay held, and no order claims a level
above L11. Bundled calibrations are COMMUNITY / UNSIGNED unless a signature is
present. Live judge calls are opt-in BYOK, and no result is a credential.
