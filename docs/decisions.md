# Decisions

Each entry gives the choice, the alternatives and the reason.

## 1. Use the latest versions of Spark, Delta, DuckDB and dbt
- **Choice:** PySpark 4.3.0, delta-spark 4.5.0, DuckDB 2.0.1 and dbt-duckdb 1.12.0, locked in `uv.lock`.
- **Alternative:** an older set of matching versions.
- **Reason:** the integration tests show they work together, including DuckDB reading a Delta table after merges and
  deletes.

## 2. Keep pandas below version 3
- **Choice:** pandas 2.x.
- **Alternative:** pandas 3, the newest.
- **Reason:** PySpark 4.3 warns that it doesn't fully support pandas 3. NumPy stays below 2.5 for a similar reason:
  pandas 2 uses calls that newer NumPy releases have deprecated.

## 3. DuckDB reads the Delta tables directly
- **Choice:** dbt models use `delta_scan()` on the Delta files.
- **Alternative:** copy the silver tables into DuckDB first.
- **Reason:** one copy of the data, so the two can't disagree.
- **Watch for:** newer Delta features such as deletion vectors are off by default here and haven't been tested with
  DuckDB. Test before turning one on.

## 4. Lower Spark's defaults for a laptop
- **Choice:** 6 cores, 4 GB for the driver, 8 shuffle partitions and 2 Delta snapshot partitions.
- **Alternative:** the defaults, such as 200 shuffle partitions.
- **Reason:** the defaults suit clusters. Here they create many tiny tasks. Revisit with measurements on full data.

## 5. Python managed by uv
- **Choice:** `uv` downloads and uses its own Python 3.12.
- **Alternative:** a Python already on the machine.
- **Reason:** everyone gets the same version. The Python first tried on the development Mac had no security
  certificates set up, which broke a dbt download.

## 6. One installable package under `src/`
- **Choice:** all Python code is in `src/knowledge_lakehouse`, run through one `lakehouse` command.
- **Alternative:** separate scripts in top-level folders.
- **Reason:** tests use the installed package, imports work the same everywhere, and Airflow can call the same commands.

## 7. Bad data goes where it could really occur
- **Choice:** Postgres holds missing and unknown IDs and duplicate customers. Mixed dates, odd amounts and repeated rows
  appear only in CSV and JSON files.
- **Alternative:** plant every error in every source.
- **Reason:** typed columns and primary keys would stop a real database from storing those errors.

## 8. Expected results come from an answer key
- **Choice:** the generator records each planted error in `truth/answer_key.csv`, and a record gets at most one of the
  file and ID errors.
- **Alternative:** judge the cleaning by looking at samples.
- **Reason:** accuracy can be measured. The pipeline must never read the `truth` folder.

## 9. A separate random stream for each part of the data
- **Choice:** customers, orders, tickets and so on each get their own stream from the same seed.
- **Alternative:** one shared stream.
- **Reason:** with one stream, an extra random draw for customers would change every order too.

## 10. All prices in US dollars
- **Choice:** UK orders are also priced in US dollars.
- **Alternative:** pounds plus exchange rates.
- **Reason:** exchange rates were left out of the smaller scope. A real UK shop would charge in pounds.

## 11. Orders are deleted outright in the source
- **Choice:** some orders vanish from Postgres after the first load, with no "deleted" flag.
- **Alternative:** a soft-delete column.
- **Reason:** it is the harder case. Filtering on `updated_at` can't see a row that no longer exists, so M2 has to find
  deletes another way.

## 12. Bronze loads only changes; silver is rebuilt in full
- **Choice:** bronze reads new and changed data. Silver is recalculated from bronze on every run.
- **Alternative:** update silver row by row too.
- **Reason:** a rejected order can become valid when its customer arrives later. Rebuilding handles that without special
  cases, and takes under a minute at 200,000 orders. At a much larger size this would need to change.

## 13. Finding deleted rows by comparing keys
- **Choice:** each load compares the full list of IDs in Postgres with bronze and marks missing rows with `_deleted_at`.
- **Alternatives:** a "deleted" flag in the source, or change data capture from the database log.
- **Reason:** it needs no changes to the source system. Reading only the IDs is cheap here.
- **Safety:** if more than 10% of a table seems to be missing, the load stops, because the source copy is probably
  incomplete.

## 14. A file is loaded once, unless its content changes
- **Choice:** compare each file's checksum with the one stored in bronze. A changed file replaces its old rows in one
  transaction.
- **Alternative:** compare file names or dates.
- **Reason:** a corrected file often keeps its name, and copying a file changes its date but not its content.

## 15. Rejected rows are kept, and every row is counted
- **Choice:** bad rows go to `quarantine` with a reason and the original values. After each table is written, the run
  stops unless rows in = rows out + quarantined + duplicates.
- **Alternative:** drop or silently repair bad rows.
- **Reason:** a join that repeats rows, or a filter that loses them, would otherwise go unnoticed.

## 16. An order's lines and returns are rejected with it
- **Choice:** when an order is quarantined, so are its lines and returns.
- **Alternative:** keep them without an order.
- **Reason:** totals from orders and from lines stay consistent. The cost is that about 0.8% of orders are missing from
  reports until their customer IDs are fixed.

## 17. Customer matching uses rules, not machine learning
- **Choice:** a few rules that need a compatible name plus a shared email or address. Unclear pairs go to a review list.
- **Alternatives:** a similarity score with a cut-off, or a trained model.
- **Reason:** each merge can be explained by one rule. A wrong merge shows one customer's orders to another, so the rules
  prefer to miss a match.
- **Known limits:** the one wrong merge in the full data is Harry and Henry Reid at the same address, because Harry is
  also short for Henry. Typos in surnames of three letters are missed on purpose, to keep names like Kim and Lim apart.

## 18. Saved web pages are reused
- **Choice:** GOV.UK pages are downloaded once and kept on disk. `lakehouse ingest --refresh-web` downloads them again.
- **Alternative:** download on every run.
- **Reason:** runs are repeatable and work offline, and the site isn't contacted needlessly. If a page's layout changes,
  the load fails with a clear message instead of storing nothing.

## 19. The accuracy report uses DuckDB, not Spark
- **Choice:** the evaluation reads the silver tables with DuckDB.
- **Alternative:** reuse the pipeline's own Spark functions.
- **Reason:** a mistake in the pipeline's code can't hide itself in the check.

## 20. Facts and dimensions, plus two summary tables
- **Choice:** a star schema (customers, products, dates, orders, order lines, returns, tickets) and two product summaries.
- **Alternatives:** one wide table, or only summaries.
- **Reason:** facts answer questions nobody planned for. The summaries make common questions short, which also helps a
  language model write correct SQL.

## 21. Gold goes live only if every test passes
- **Choice:** dbt builds and tests in a separate file, which then replaces the live one (write-audit-publish).
- **Alternative:** build directly in the live file.
- **Reason:** a failed test would otherwise leave wrong or half-built tables where the chatbot reads them.

## 22. "Last month" is the latest complete month in the data
- **Choice:** `dim_dates.is_latest_full_month` marks it.
- **Alternative:** the month before today's date.
- **Reason:** the made-up data ends in December 2025, so today's date would give empty answers.

## 23. Return rate is only given per product, not per month
- **Choice:** the monthly table has sales and returns side by side, with a warning not to divide them.
- **Alternative:** a monthly return rate.
- **Reason:** many returns belong to the previous month's sales, so the result would mislead.

## 24. No contact details in gold
- **Choice:** emails, phone numbers, addresses and ticket text stay in silver. Gold keeps names and cities.
- **Alternative:** copy every column.
- **Reason:** the chatbot reads gold, and it can't reveal what isn't there.

## 25. Column descriptions are stored in DuckDB
- **Choice:** dbt saves each description as a comment in the database.
- **Alternative:** keep them only in the dbt documentation.
- **Reason:** the chatbot can read what a column means from the same place as the data, so there is one version.

## 26. Local models through Ollama
- **Choice:** `qwen3.5:4b` writes answers, SQL and ticket labels. `nomic-embed-text` makes embeddings. Both names are
  settings.
- **Alternatives:** a paid API, a larger local model, or one model for both jobs.
- **Reason:** free, and customer text stays on the computer. The chat model couldn't embed a whole policy page in the
  Ollama version used, and the search model is only 274 MB. The cost is weaker answers than a large hosted model.

## 27. The processor is a setting
- **Choice:** `LAKEHOUSE_MODEL_USE_GPU`, on by default.
- **Alternative:** let Ollama decide.
- **Reason:** on the development Mac, the graphics chip varied from 4 to 29 tokens a second within a minute, while the main
  processor was steady at about 28.

## 28. Tickets are labelled ahead of time, in batches
- **Choice:** the model picks one of 15 topics for each ticket, 10 tickets per request. Labels are saved with the model,
  label version and a hash of the text.
- **Alternatives:** read tickets when a question is asked, or send one per request.
- **Reason:** SQL can count labels, but not free text. Batching cut the time per ticket from about 12 seconds to 1.1 (part of
  that came from the processor setting). Only new or changed tickets are labelled again.

## 29. Personal data is masked before any model or index sees a ticket
- **Choice:** patterns for emails and phone numbers, plus the customer's own name from the ticket.
- **Alternative:** a model that recognises names.
- **Reason:** simple and testable, and the answer key shows whether anything is missed. It would not catch other people's
  names, which this made-up data doesn't contain.

## 30. Policies are split by section
- **Choice:** one passage per numbered section, with its title, version and page. PDF tables are read as rows.
- **Alternative:** pieces of a fixed length.
- **Reason:** a section is a complete rule, and an answer can cite it. Fixed lengths can cut a table in half.

## 31. Generated SQL passes two barriers
- **Choice:** a parser allows one SELECT on approved tables with approved functions, and adds a row limit. The database
  connection is also read-only, has no file or network access, and stops a query after 10 seconds.
- **Alternatives:** rely on the prompt, or block a list of dangerous words.
- **Reason:** a prompt is a request, not a control, and a list of bad words always misses something.

## 32. Code, not the model, decides order refunds
- **Choice:** a refund question with an order number is answered by fixed SQL and a few rules in code. The order date decides
  the policy version. An integration test checks that the limits in code match the policy PDF.
- **Alternative:** give the model the order and the policy.
- **Reason:** I tried that first. The model said 26 days was past a 30-day limit. The rules are exact and money is
  involved, and the answer now takes 0.04 seconds instead of 19. The cost: a new policy version needs a code change.

## 33. Answers without evidence are withheld
- **Choice:** a document answer needs a valid citation, and every number in an answer must appear in its evidence.
  Otherwise the assistant says it couldn't find the answer, or shows the query result itself.
- **Alternative:** show whatever the model writes.
- **Reason:** a wrong number that sounds sure is worse than no answer. This doesn't catch wrong wording around right numbers.

## 34. Evaluation questions are split into practice and test
- **Choice:** prompts are tuned on practice questions and scored on 30 test questions. Once test answers have been read and
  acted on, that set becomes practice and a new one is written before the next change.
- **Alternative:** one set for everything.
- **Reason:** a score on questions used for tuning looks better than it should. Search, SQL and answers are scored apart, to
  show which step failed.

## 35. The model answers first and judges last
- **Choice:** in structured replies, "can this be answered?" comes after the SQL or the answer.
- **Alternative:** ask it first.
- **Reason:** a model writes from left to right. Asked to judge first, it gave up on questions it could answer.

## 36. Code checks totals and rates
- **Choice:** a question for one figure rejects a query that returns several rows. A product's own rate can't be averaged or
  used for a category. The model gets the reason and tries again, up to three times.
- **Alternative:** explain this in the prompt.
- **Reason:** I tried both. Two extra prompt rules broke two answers that had been right, while the code check only acts
  when something is wrong. It doesn't cover rankings or made-up definitions.

## 37. Code checks the period
- **Choice:** if a question names a year or month, the dates in the SQL must include it, and a whole year can't be answered
  from one month. The model sees all its failed attempts when it tries again.
- **Alternative:** a prompt rule, or showing only the latest error.
- **Reason:** figures for the wrong period look convincing. With only the latest error, the model went back to its first
  mistake. The check can't tell whether the right date column was used, such as the order date or the return date.

## 38. Airflow only starts commands, from its own environment
- **Choice:** each Airflow task runs one `lakehouse` command. Airflow has its own folder, lock file and Python environment,
  locked to the versions its team tested.
- **Alternative:** import the pipeline code inside Airflow, or install everything together.
- **Reason:** Airflow pins many packages that could clash with Spark, dbt and Streamlit. Steps can also be run and tested
  without Airflow. The cost is a second environment.

## 39. Started by hand, one task at a time
- **Choice:** no schedule, one run and one task at a time, and a few automatic retries.
- **Alternative:** a nightly schedule and parallel tasks.
- **Reason:** the data doesn't change by itself. Two runs would write to the same tables, and Spark and the language model
  don't fit in 16 GB of memory together.

## 40. Sample data and scoring stay outside the workflow
- **Choice:** Airflow starts at loading. Creating the sample data and scoring against the answer key are separate commands.
- **Alternative:** one workflow for everything.
- **Reason:** a real pipeline doesn't create its own sources, and it must never read the answer key.
