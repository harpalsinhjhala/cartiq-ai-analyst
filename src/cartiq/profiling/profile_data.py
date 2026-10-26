"""Profile the raw CSV files before any modelling decisions are made.

Run with:  python -m cartiq.profiling.profile_data

Writes a machine-generated report to docs/profile/AUTO_PROFILE.md.
The human interpretation of that report lives in docs/DATA_PROFILE.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[3]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
OUTPUT_PATH = PROJECT_ROOT / "docs" / "profile" / "AUTO_PROFILE.md"

# Primary key of each raw file, as we expect it to be.
PRIMARY_KEYS: dict[str, list[str]] = {
    "dim_customer": ["customer_id"],
    "dim_product": ["product_id"],
    "fact_orders": ["order_id"],
    "fact_inventory": ["product_id", "date"],
    "fact_marketing": ["campaign_id", "date"],
}

# (child table, child column, parent table, parent column)
FOREIGN_KEYS: list[tuple[str, str, str, str]] = [
    ("fact_orders", "customer_id", "dim_customer", "customer_id"),
    ("fact_orders", "product_id", "dim_product", "product_id"),
    ("fact_inventory", "product_id", "dim_product", "product_id"),
]

DATE_COLUMNS: dict[str, list[str]] = {
    "dim_customer": ["registration_date", "first_order_date"],
    "fact_orders": ["order_date"],
    "fact_inventory": ["date"],
    "fact_marketing": ["date"],
}

# Orders up to this many minutes late are still flagged is_on_time = 1 in the source data.
ON_TIME_GRACE_MINUTES = 5

# Columns with this many distinct values or fewer get a full value-count listing.
MAX_CATEGORIES_TO_LIST = 25


@dataclass
class CheckResult:
    """Outcome of a single data check."""

    name: str
    failing_rows: int
    total_rows: int
    note: str = ""

    @property
    def status(self) -> str:
        return "PASS" if self.failing_rows == 0 else "FAIL"


def load_raw_tables(raw_dir: Path = RAW_DIR) -> dict[str, pd.DataFrame]:
    """Read every CSV in the raw folder, parsing known date columns."""
    tables: dict[str, pd.DataFrame] = {}
    for csv_path in sorted(raw_dir.glob("*.csv")):
        name = csv_path.stem
        df = pd.read_csv(csv_path)
        for col in DATE_COLUMNS.get(name, []):
            df[col] = pd.to_datetime(df[col], errors="coerce")
        tables[name] = df
    return tables


def profile_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return one row per column: dtype, nulls, distinct count, min and max."""
    rows = []
    for col in df.columns:
        series = df[col]
        is_numeric = pd.api.types.is_numeric_dtype(series)
        is_date = pd.api.types.is_datetime64_any_dtype(series)
        is_orderable = is_numeric or is_date
        rows.append(
            {
                "column": col,
                "dtype": str(series.dtype),
                "nulls": int(series.isna().sum()),
                "null_pct": round(100 * series.isna().mean(), 2),
                "distinct": int(series.nunique(dropna=True)),
                "min": series.min() if is_orderable else "",
                "max": series.max() if is_orderable else "",
            }
        )
    return pd.DataFrame(rows)


def list_categories(df: pd.DataFrame) -> dict[str, pd.Series]:
    """Value counts for every low-cardinality text column."""
    categories: dict[str, pd.Series] = {}
    for col in df.select_dtypes(include="object").columns:
        if df[col].nunique(dropna=True) <= MAX_CATEGORIES_TO_LIST:
            categories[col] = df[col].value_counts(dropna=False)
    return categories


def check_primary_keys(tables: dict[str, pd.DataFrame]) -> list[CheckResult]:
    """Each expected primary key must be unique and non-null."""
    results = []
    for table, keys in PRIMARY_KEYS.items():
        df = tables[table]
        duplicates = int(df.duplicated(subset=keys, keep=False).sum())
        null_keys = int(df[keys].isna().any(axis=1).sum())
        results.append(
            CheckResult(
                name=f"PK unique: {table}({', '.join(keys)})",
                failing_rows=duplicates + null_keys,
                total_rows=len(df),
                note=f"{duplicates} rows in duplicate groups, {null_keys} null keys",
            )
        )
        exact_dupes = int(df.duplicated(keep="first").sum())
        results.append(
            CheckResult(
                name=f"No fully duplicated rows: {table}",
                failing_rows=exact_dupes,
                total_rows=len(df),
            )
        )
    return results


def check_foreign_keys(tables: dict[str, pd.DataFrame]) -> list[CheckResult]:
    """Every child key must exist in the parent table."""
    results = []
    for child, child_col, parent, parent_col in FOREIGN_KEYS:
        child_values = tables[child][child_col]
        orphans = int((~child_values.isin(tables[parent][parent_col])).sum())
        results.append(
            CheckResult(
                name=f"FK: {child}.{child_col} -> {parent}.{parent_col}",
                failing_rows=orphans,
                total_rows=len(child_values),
            )
        )
    return results


def check_business_rules(tables: dict[str, pd.DataFrame]) -> list[CheckResult]:
    """Cross-field consistency checks that will shape Silver cleaning rules."""
    orders = tables["fact_orders"]
    customers = tables["dim_customer"]
    products = tables["dim_product"]
    marketing = tables["fact_marketing"]
    inventory = tables["fact_inventory"]
    results: list[CheckResult] = []

    def add(name: str, mask: pd.Series, total: int, note: str = "") -> None:
        results.append(CheckResult(name, int(mask.sum()), total, note))

    # --- Orders: delivery timing ---
    n = len(orders)
    computed_delay = orders["delivery_minutes"] - orders["promised_minutes"]
    add(
        "orders: delay_minutes = delivery_minutes - promised_minutes",
        (computed_delay - orders["delay_minutes"]).abs() > 0.01,
        n,
    )
    add(
        "orders: is_on_time=1 but delay_minutes > 0 (strict rule)",
        (orders["is_on_time"] == 1) & (orders["delay_minutes"] > 0),
        n,
        "expected to fail: the data uses a grace window, see next check",
    )
    add(
        f"orders: is_on_time = (delay_minutes <= {ON_TIME_GRACE_MINUTES}) (grace rule)",
        orders["is_on_time"] != (orders["delay_minutes"] <= ON_TIME_GRACE_MINUTES).astype(int),
        n,
    )
    status_from_delay = pd.cut(
        orders["delay_minutes"],
        bins=[-float("inf"), 5, 15, float("inf")],
        labels=["On Time", "Slightly Delayed", "Significantly Delayed"],
    ).astype(str)
    add(
        "orders: delivery_status matches delay bands (<=5, 6-15, >15)",
        orders["delivery_status"] != status_from_delay,
        n,
    )
    part_from_hour = pd.cut(
        orders["order_hour"],
        bins=[-1, 5, 11, 16, 20, 23],
        labels=["Late Night", "Morning", "Afternoon", "Evening", "Night"],
    ).astype(str)
    add(
        "orders: day_part matches order_hour",
        orders["day_part"].str.split(" (", regex=False).str[0] != part_from_hour,
        n,
    )
    add(
        "orders: sentiment consistent with rating (1-2 Neg, 5 Pos)",
        ((orders["rating"] <= 2) & (orders["sentiment"] != "Negative"))
        | ((orders["rating"] == 5) & (orders["sentiment"] != "Positive")),
        n,
    )
    late = orders["is_on_time"] == 0
    add(
        "orders: late order without delay_reason",
        late & orders["delay_reason"].isna(),
        int(late.sum()),
        "denominator = late orders",
    )
    add(
        "orders: on-time order with a delay_reason",
        ~late & orders["delay_reason"].notna(),
        int((~late).sum()),
        "denominator = on-time orders",
    )

    # --- Orders: amounts ---
    for col in ["quantity", "order_total", "gross_margin", "delivery_minutes", "distance_km"]:
        add(f"orders: {col} < 0", orders[col] < 0, n)
    add("orders: quantity = 0", orders["quantity"] == 0, n)
    add("orders: gross_margin > order_total", orders["gross_margin"] > orders["order_total"], n)
    add("orders: rating outside 1-5", ~orders["rating"].between(1, 5), n)

    # order_total vs product price * quantity
    product_prices = products[["product_id", "price", "margin_pct"]]
    priced = orders.merge(product_prices, on="product_id", how="left")
    expected_total = priced["price"] * priced["quantity"]
    add(
        "orders: order_total = price * quantity (within 1%)",
        ((priced["order_total"] - expected_total).abs() / expected_total) > 0.01,
        n,
    )
    expected_margin = priced["order_total"] * priced["margin_pct"] / 100
    margin_error = (priced["gross_margin"] - expected_margin).abs() / expected_margin
    add("orders: gross_margin = order_total * margin_pct (within 1%)", margin_error > 0.01, n)

    # --- Customers ---
    m = len(customers)
    add(
        "customers: registration_date after first_order_date",
        customers["registration_date"] > customers["first_order_date"],
        m,
    )
    first_actual = orders.groupby("customer_id")["order_date"].min()
    joined = customers.set_index("customer_id").join(first_actual.rename("first_actual"))
    has_orders = joined["first_actual"].notna()
    add(
        "customers: first_order_date matches min(order_date) in fact_orders",
        has_orders & (joined["first_order_date"] != joined["first_actual"]),
        int(has_orders.sum()),
        "denominator = customers that appear in fact_orders",
    )
    add("customers: never appear in fact_orders", ~has_orders, m)
    add(
        "customers: city has leading/trailing whitespace",
        customers["city"] != customers["city"].str.strip(),
        m,
    )
    add(
        "customers: pincode is not 6 digits",
        customers["pincode"].astype(str).str.len() != 6,
        m,
    )

    # --- Products ---
    p = len(products)
    add("products: price > mrp", products["price"] > products["mrp"], p)
    add(
        "products: min_stock_level > max_stock_level",
        products["min_stock_level"] > products["max_stock_level"],
        p,
    )
    add("products: never ordered", ~products["product_id"].isin(orders["product_id"]), p)

    # --- Marketing ---
    k = len(marketing)
    add("marketing: clicks > impressions", marketing["clicks"] > marketing["impressions"], k)
    add("marketing: conversions > clicks", marketing["conversions"] > marketing["clicks"], k)
    for col in ["impressions", "clicks", "conversions", "spend", "revenue_generated"]:
        add(f"marketing: {col} < 0", marketing[col] < 0, k)
    computed_roas = marketing["revenue_generated"] / marketing["spend"]
    add(
        "marketing: roas = revenue_generated / spend (abs diff > 0.01)",
        (computed_roas - marketing["roas"]).abs() > 0.01,
        k,
        f"correlation stored vs computed = {computed_roas.corr(marketing['roas']):.3f}",
    )
    add(
        "marketing: campaign_id is unique per row (i.e. a row id, not a campaign)",
        marketing["campaign_id"].duplicated(),
        k,
        f"{marketing['campaign_name'].nunique()} distinct campaign_name values",
    )

    # --- Inventory ---
    i = len(inventory)
    add("inventory: stock_received < 0", inventory["stock_received"] < 0, i)
    add("inventory: damaged_stock < 0", inventory["damaged_stock"] < 0, i)
    add(
        "inventory: damaged_stock > stock_received",
        inventory["damaged_stock"] > inventory["stock_received"],
        i,
    )

    return results


def date_coverage(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Min/max and number of distinct days for each date column."""
    rows = []
    for table, cols in DATE_COLUMNS.items():
        for col in cols:
            series = tables[table][col]
            rows.append(
                {
                    "table": table,
                    "column": col,
                    "min": series.min().date(),
                    "max": series.max().date(),
                    "distinct_days": series.dt.normalize().nunique(),
                    "unparseable": int(series.isna().sum()),
                }
            )
    return pd.DataFrame(rows)


def to_markdown_table(df: pd.DataFrame) -> str:
    """Render a DataFrame as a GitHub markdown table without extra dependencies."""
    header = "| " + " | ".join(str(c) for c in df.columns) + " |"
    divider = "|" + "|".join("---" for _ in df.columns) + "|"
    body = ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join([header, divider, *body])


def checks_to_frame(checks: list[CheckResult]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "check": c.name,
                "status": c.status,
                "failing": c.failing_rows,
                "of": c.total_rows,
                "pct": round(100 * c.failing_rows / c.total_rows, 2) if c.total_rows else 0,
                "note": c.note,
            }
            for c in checks
        ]
    )


def build_report(tables: dict[str, pd.DataFrame]) -> str:
    """Assemble the full markdown report."""
    lines = [
        "# Auto-generated data profile",
        "",
        "Generated by `python -m cartiq.profiling.profile_data`. Do not edit by hand.",
        "",
        "## Row counts",
        "",
        to_markdown_table(
            pd.DataFrame(
                [{"table": t, "rows": len(df), "columns": df.shape[1]} for t, df in tables.items()]
            )
        ),
        "",
        "## Date coverage",
        "",
        to_markdown_table(date_coverage(tables)),
        "",
        "## Primary and foreign keys",
        "",
        to_markdown_table(checks_to_frame(check_primary_keys(tables) + check_foreign_keys(tables))),
        "",
        "## Business-rule checks",
        "",
        to_markdown_table(checks_to_frame(check_business_rules(tables))),
        "",
    ]
    for name, df in tables.items():
        lines += [f"## Table: {name}", "", to_markdown_table(profile_columns(df)), ""]
        for col, counts in list_categories(df).items():
            counts_df = counts.rename_axis("value").reset_index(name="rows")
            lines += [f"**{name}.{col}** values:", "", to_markdown_table(counts_df), ""]
    return "\n".join(lines)


def main() -> None:
    tables = load_raw_tables()
    report = build_report(tables)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(report, encoding="utf-8")
    print(f"Profiled {len(tables)} tables -> {OUTPUT_PATH.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
