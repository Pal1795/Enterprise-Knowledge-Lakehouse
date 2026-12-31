"""Finds customer records that belong to the same person.

Merging two different people is worse than missing a match, because it would show one person's orders
to another. So a match always needs a compatible name plus shared contact details, and unclear pairs go
to a review list instead.
"""

from collections.abc import Iterable

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F  # noqa: N812

from knowledge_lakehouse.transforms.reference import nickname_pairs

MATCH, REVIEW = "match", "review"
MIN_LENGTH_FOR_TYPOS = 4  # shorter surnames, such as Kim and Lim, must be equal


def find_matches(spark: SparkSession, customers: DataFrame) -> DataFrame:
    """Pairs of records with a decision and the rule behind it. Unrelated pairs are left out."""
    pairs = _candidate_pairs(_comparable(customers))
    pairs = pairs.withColumn("same_last_name", _same_last_name())
    pairs = _compare_first_names(spark, pairs)
    pairs = pairs.withColumn("rule", _rule()).where("rule IS NOT NULL")
    is_review = F.col("rule").startswith("review_")
    return pairs.select(
        F.col("a.customer_id").alias("customer_id"),
        F.col("b.customer_id").alias("other_customer_id"),
        F.when(is_review, REVIEW).otherwise(MATCH).alias("decision"),
        F.regexp_replace("rule", "^review_", "").alias("rule"),
    )


def assign_person_ids(spark: SparkSession, customers: DataFrame, matches: DataFrame) -> DataFrame:
    """Give all records of one person the same `person_id`: the lowest customer ID among them."""
    # Only matched pairs are collected, a small share of the table.
    edges = matches.where(F.col("decision") == MATCH).select("customer_id", "other_customer_id").collect()
    groups = group_connected((row[0], row[1]) for row in edges)
    mapping = spark.createDataFrame(list(groups.items()), "customer_id bigint, person_id bigint")
    return customers.join(F.broadcast(mapping), "customer_id", "left").withColumn(
        "person_id", F.coalesce("person_id", "customer_id")
    )


def group_connected(pairs: Iterable[tuple[int, int]]) -> dict[int, int]:
    """Map every ID to the lowest ID it is linked to, directly or through others (union-find)."""
    parent: dict[int, int] = {}

    def root(item: int) -> int:
        parent.setdefault(item, item)
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    for left, right in pairs:
        low, high = sorted((root(left), root(right)))
        parent[high] = low
    return {item: root(item) for item in parent}


def _comparable(customers: DataFrame) -> DataFrame:
    def letters(column: str) -> Column:
        return F.regexp_replace(F.lower(column), r"[^\p{L}]", "")

    return customers.select(
        "customer_id",
        letters("first_name").alias("first"),
        letters("last_name").alias("last"),
        F.lower(F.trim("email")).alias("email"),
        F.regexp_replace("phone", r"\D", "").alias("phone"),
        F.lower(F.concat_ws("|", F.trim("street"), F.regexp_replace("postcode", " ", ""))).alias("address"),
    ).cache()


def _candidate_pairs(records: DataFrame) -> DataFrame:
    """Compare only records that share an email, phone or address, not every record with every other."""
    a, b = records.alias("a"), records.alias("b")
    shared = [
        a.join(b, F.expr(f"a.{column} = b.{column} AND a.customer_id < b.customer_id")).select(
            F.struct("a.*").alias("a"), F.struct("b.*").alias("b")
        )
        for column in ("email", "phone", "address")
    ]
    pairs = shared[0].unionByName(shared[1]).unionByName(shared[2]).distinct()
    for column in ("email", "phone", "address"):
        pairs = pairs.withColumn(f"same_{column}", F.col(f"a.{column}") == F.col(f"b.{column}"))
    return pairs


def _same_last_name() -> Column:
    a, b = F.col("a.last"), F.col("b.last")
    long_enough = F.least(F.length(a), F.length(b)) >= MIN_LENGTH_FOR_TYPOS
    return (a == b) | (long_enough & (F.levenshtein(a, b) <= 1))


def _compare_first_names(spark: SparkSession, pairs: DataFrame) -> DataFrame:
    """Add `first_name_match`: `full` (equal or a nickname), `initial` (`D.` and `Diego`) or `none`."""
    both_ways = [pair for formal, nick in nickname_pairs() for pair in ((formal, nick), (nick, formal))]
    nicknames = spark.createDataFrame(both_ways, "name_a string, name_b string").distinct()
    a, b = F.col("a.first"), F.col("b.first")
    pairs = pairs.join(
        F.broadcast(nicknames), (a == F.col("name_a")) & (b == F.col("name_b")), "left"
    ).withColumn("is_nickname", F.col("name_a").isNotNull())
    one_is_initial = F.least(F.length(a), F.length(b)) == 1
    same_initial = F.substring(a, 1, 1) == F.substring(b, 1, 1)
    return pairs.withColumn(
        "first_name_match",
        F.when((a == b) | F.col("is_nickname"), "full")
        .when(one_is_initial & same_initial, "initial")
        .otherwise("none"),
    )


def _rule() -> Column:
    email, phone, address = F.col("same_email"), F.col("same_phone"), F.col("same_address")
    last, first = F.col("same_last_name"), F.col("first_name_match")
    full, initial = first == "full", first == "initial"
    return (
        F.when(email & last & (full | initial), "same_email_and_name")
        .when(phone & address & last & full, "same_phone_address_and_name")
        .when(address & last & full, "same_address_and_name")
        # An initial could be a relative at the same address, so a person should decide.
        .when(address & last & initial, "review_same_address_and_initial")
        .when(email, "review_same_email_different_name")
    )
