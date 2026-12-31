# Assistant accuracy (full data)

Local models: `qwen3.5:4b-q4_K_M` for answers, `nomic-embed-text` for search.

## Read by hand

The scores further down only check for expected words and numbers, so the test answers were also read by hand.

| Test questions | Automatic check | Read by hand |
|---|---|---|
| First set, first version | 27 of 30 | 24 of 30 |
| Second set, after the first fix for totals | 24 of 30 | 23 of 30 |
| Second set, after more checks in code | 23 of 30 | 22 of 30 |
| Third set, final version with the period check | 24 of 30 | **24 of 30** |

Each set has different questions, so scores of different sets can't be compared directly. Each was written before the change it
tests, and no test question was edited afterwards. Older sets became practice questions.

**The period check works.** Twelve questions in the third set name a year, quarter or month and need data (M13 to M22, M26, M27).
All twelve used the right period.

**What is still wrong in the final version:**

| Question | Problem |
|---|---|
| M16 Product with the most returns in 2024 | Right product, but the figure is its best month (114), not the year (808) |
| M21 Category with the most returns in 2024 | Speakers, from one product in one month. The right answer is Earbuds with 1,526. |
| M15 Number of returns refunded in 2024 | Gave the amount of money instead of the number, 8,494 |
| M29 Customer satisfaction in 2025 | The data has none. It gave an unrelated and meaningless rate. |
| M03 Approver of a 1,500 dollar claim | Said line manager. Above 1,000 dollars it is the department head. |
| M12 GOV.UK on proof of purchase | Right at first, then adds a comparison nobody asked for |

M16 and M21 are the most serious, because they look convincing. The code checks cover questions for one figure, but not
rankings ("which ... had the most"), where the model can still rank single months or products instead of totals. One practice
question that had been right (P16, returns by category) now fails in the same way.

Figures, and rankings above all, still need checking against the SQL shown on the page.

The ticket wordings come from templates, so label accuracy would be lower on real messages.

## Test questions, final version

| Kind | Right passage found | SQL result right | Final answer right |
|---|---|---|---|
| documents | 12 of 12 | 0 of 0 | 10 of 12 |
| data | 0 of 0 | 7 of 10 | 7 of 10 |
| order | 2 of 2 | 0 of 0 | 3 of 3 |
| both | 2 of 2 | 2 of 2 | 2 of 2 |
| none | 0 of 0 | 0 of 0 | 2 of 3 |
| all | 16 of 16 | 9 of 12 | 24 of 30 |

Median time per question: 16.0 seconds.

Wrong answers:

- **M03** Who approves an expense claim of 1,500 dollars?
  - A line manager approves an expense claim of 1,500 dollars.
- **M12** According to GOV.UK, can I ask a customer for proof of purchase?
  - GOV.UK allows you to ask the customer for proof of purchase such as a sales receipt or bank statement. Quillmark Electronics may also request an order number and postcode before discussing an order. GOV.UK is less strict than Quillmark's policy because it does not forbid asking for these details, whereas Quillmark explicitly states agents never ask for a full card number or password.
- **M15** How many returns were refunded in 2024?
  - In 2024, a total of $1,549,556.44 was refunded.
- **M16** Which product had the most returns in 2024?
  - The X200 Speaker had the most returns in 2024 with 114.
- **M21** Which category had the most returns in 2024?
  - The category with the most returns in 2024 is Speakers, with a total of 114 returns.
- **M29** How satisfied were our customers in 2025?
  - In 2025, the total number of customers was 8106 with a return rate of 90.92%.

## Practice questions, final version (used for tuning)

| Kind | Right passage found | SQL result right | Final answer right |
|---|---|---|---|
| documents | 32 of 33 | 0 of 0 | 30 of 33 |
| data | 0 of 0 | 20 of 23 | 20 of 23 |
| order | 5 of 5 | 0 of 0 | 7 of 7 |
| both | 4 of 4 | 4 of 4 | 4 of 4 |
| none | 0 of 0 | 0 of 0 | 6 of 9 |
| all | 41 of 42 | 24 of 27 | 67 of 76 |

Median time per question: 10.5 seconds.

Wrong answers:

- **P13** What is the refund policy for Bluetooth speakers?
  - Bluetooth speakers are covered by the general rules for opened products, which allow returns within 14 days with a full refund minus a 15% restocking fee.
- **T10** What is the hotel limit per night in Chicago?
  - I couldn't find the answer in the company's policies or data.
- **T30** Which supplier makes the X200 speaker?
  - The X200 speaker is made by Quillmark.
- **P16** How many returns did each category get in December 2025?
  - In December 2025, the return counts by category were: Speakers (101, 13, 9, 8), Power Banks (50, 19, 15, 15, 15, 14), Earbuds (50, 18, 17, 12, 12, 12, 10, 10, 10, 9, 9, 9, 8, 8), Headphones (44, 16, 12, 10, 10, 9, 8), Smart Home (18, 15, 14, 12, 10, 10, 8), Webcams (16, 12, 10), Keyboards (11, 8), Mice (11, 9),
- **N09** Can a customer change the delivery address after the order has shipped?
  - No, an address can only be changed before the order has shipped.
- **N18** How many support tickets have we received about headphones?
  - We have received 75 support tickets about headphones.
- **N22** What is the most common reason for returning headphones?
  - The most common reason for returning headphones is faulty.
- **N28** Which employee handled the most support tickets?
  - Five employees handled the most support tickets: Ivan Ferrari, Valerie Brooks, Matthew Eriksson, Mohammed Campbell, and Yasmin Dean. Each of them handled 4 tickets.
- **N29** What was our profit in 2025?
  - Our profit in 2025 was $32,197,456.73.

## Personal data in tickets

| Kind | In the tickets | Still visible |
|---|---|---|
| email | 854 | 0 |
| name | 2,475 | 0 |
| phone | 874 | 0 |

## Ticket labels

| Wording | Labelled tickets | Right label |
|---|---|---|
| main | 493 | 491 |
| kept apart | 107 | 101 |
