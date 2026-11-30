// Parameter
DataRoot = "https://raw.githubusercontent.com/YOUR-GITHUB-NAME/au-mining-dashboard/main/data/"

// dim_date
let
    Start = #date(2000, 1, 1),
    Stop = #date(2032, 12, 31),
    Days = List.Dates(Start, Duration.Days(Stop - Start) + 1, #duration(1, 0, 0, 0)),
    AsTable = Table.FromList(Days, Splitter.SplitByNothing(), {"Date"}),
    Typed = Table.TransformColumnTypes(AsTable, {{"Date", type date}}),
    Y = Table.AddColumn(Typed, "Year", each Date.Year([Date]), Int64.Type),
    YM = Table.AddColumn(Y, "YearMonth", each Date.ToText([Date], [Format = "yyyy-MM", Culture = "en-US"]), type text),
    YQ = Table.AddColumn(YM, "YearQuarter", each Text.From(Date.Year([Date])) & "-Q" & Text.From(Date.QuarterOfYear([Date])), type text),
    FY = Table.AddColumn(YQ, "FinancialYear", each let s = if Date.Month([Date]) >= 7 then Date.Year([Date]) else Date.Year([Date]) - 1 in Text.From(s) & "-" & Text.End(Text.From(s + 1), 2), type text)
in
    FY

// usgs_product
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "dim_series.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Totals = Table.SelectRows(Promoted, each [metric] = "world_total"),
    Kept = Table.SelectColumns(Totals, {"benchmark", "commodity_key"}),
    Renamed = Table.RenameColumns(Kept, {{"benchmark", "product"}}),
    Unique = Table.Distinct(Renamed),
    Typed = Table.TransformColumnTypes(Unique, {{"product", type text}, {"commodity_key", type text}})
in
    Typed

// dim_commodity
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "dim_commodity.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"commodity_key", type text}, {"commodity", type text}, {"sort_order", Int64.Type}, {"trade_key", type text}, {"mine_key", type text}, {"benchmark", type text}, {"price_unit", type text}, {"monthly_series_id", type text}, {"limitation", type text}}, "en-US")
in
    Typed

// dim_source
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "dim_source.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"source_id", type text}, {"source_name", type text}, {"publisher", type text}, {"url", type text}, {"licence", type text}, {"expected_frequency", type text}}, "en-US")
in
    Typed

// dim_series
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "dim_series.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"series_id", type text}, {"series_name", type text}, {"metric", type text}, {"commodity_key", type text}, {"geography", type text}, {"unit", type text}, {"frequency", type text}, {"source_id", type text}, {"benchmark", type text}, {"data_note", type text}}, "en-US")
in
    Typed

// fact_series
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "fact_series.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"series_id", type text}, {"date", type date}, {"value", type number}, {"data_type", type text}, {"vintage", type text}, {"is_latest", Int64.Type}, {"retrieved_at", type text}}, "en-US")
in
    Typed

// fact_trade_country
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "fact_trade_country.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"date", type date}, {"trade_key", type text}, {"sitc", type text}, {"country", type text}, {"value_aud", type number}, {"retrieved_at", type text}}, "en-US")
in
    Typed

// fact_trade_state
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "fact_trade_state.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"date", type date}, {"trade_key", type text}, {"sitc", type text}, {"state", type text}, {"value_aud", type number}, {"retrieved_at", type text}}, "en-US")
in
    Typed

// mines
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "mines.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"mine_id", type text}, {"name", type text}, {"state", type text}, {"latitude", type number}, {"longitude", type number}, {"status", type text}, {"commodity_group", type text}, {"mine_key", type text}, {"first_seen", type date}, {"last_seen", type date}, {"in_latest", Int64.Type}}, "en-US")
in
    Typed

// mine_changes
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "mine_changes.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"detected_date", type date}, {"mine_id", type text}, {"name", type text}, {"state", type text}, {"commodity_group", type text}, {"mine_key", type text}, {"change", type text}, {"old_status", type text}, {"new_status", type text}}, "en-US")
in
    Typed

// projects
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "projects.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"vintage", type text}, {"project_id", type text}, {"project", type text}, {"company", type text}, {"state", type text}, {"commodity", type text}, {"status", type text}, {"estimated_cost", type text}, {"start", type text}, {"mine_key", type text}}, "en-US")
in
    Typed

// source_status
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "source_status.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"source_id", type text}, {"last_attempt_utc", type text}, {"last_success_utc", type text}, {"status", type text}, {"latest_observation", type text}, {"rows_total", Int64.Type}, {"rows_added", Int64.Type}, {"rows_revised", Int64.Type}, {"message", type text}}, "en-US"),
    Stamped = Table.TransformColumns(Typed, {{"last_attempt_utc", each if _ = null or _ = "" then null else DateTime.FromText(Text.Replace(Text.Start(_, 19), "T", " "), [Culture = "en-US"]), type nullable datetime}, {"last_success_utc", each if _ = null or _ = "" then null else DateTime.FromText(Text.Replace(Text.Start(_, 19), "T", " "), [Culture = "en-US"]), type nullable datetime}})
in
    Stamped

// run_log
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "run_log.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"run_utc", type text}, {"source_id", type text}, {"status", type text}, {"rows_added", Int64.Type}, {"rows_revised", Int64.Type}, {"message", type text}}, "en-US"),
    Stamped = Table.TransformColumns(Typed, {{"run_utc", each if _ = null or _ = "" then null else DateTime.FromText(Text.Replace(Text.Start(_, 19), "T", " "), [Culture = "en-US"]), type nullable datetime}})
in
    Stamped

// gaps
let
    Source = Csv.Document(Web.Contents(DataRoot, [RelativePath = "gaps.csv"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Promoted, {{"commodity", type text}, {"indicator", type text}, {"reason", type text}, {"substitute", type text}}, "en-US")
in
    Typed
