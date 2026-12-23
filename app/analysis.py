import pandas as pd
import numpy as np
from io import BytesIO
from textwrap import wrap


def chart_spec(df, question=""):
    nums = list(df.select_dtypes("number"))
    if not nums:
        return None
    labels = [c for c in df if c not in nums]
    dates = [
        c
        for c in df
        if any(t in c.lower() for t in ("date", "year", "month", "time", "week"))
    ]
    q = question.lower()
    if len(df) == 1:
        return dict(kind="metric", y=nums[0])
    if "heatmap" in q and len(nums) > 1:
        return dict(kind="heatmap")
    if "box" in q:
        return dict(kind="box", y=nums[-1])
    if "histogram" in q or len(df.columns) == 1:
        return dict(kind="histogram", x=nums[0])
    x = (dates or labels or nums)[0]
    y = next((n for n in nums if n != x), None)
    if not y:
        return dict(kind="histogram", x=nums[0])
    kind = "line" if dates or "line chart" in q else "bar" if labels else "scatter"
    return dict(kind=kind, x=x, y=y)


def figure(df, spec):
    import plotly.express as px

    kind = spec["kind"]
    if kind == "heatmap":
        return px.imshow(
            df.corr(numeric_only=True), zmin=-1, zmax=1, color_continuous_scale="RdBu_r"
        )
    if kind == "line":
        df = df.sort_values(spec["x"])
    return getattr(px, kind)(df, **{k: v for k, v in spec.items() if k != "kind"})


def forecast(df, date, value, horizon):
    series = df.groupby(pd.to_datetime(df[date]))[value].sum(min_count=1).sort_index()
    if (
        len(series) < 4
        or not pd.infer_freq(series.index)
        or not np.isfinite(series).all()
    ):
        raise ValueError(
            "Need at least four regularly spaced dates with finite totals."
        )
    slope, intercept = np.polyfit(np.arange(len(series)), series, 1)
    future = pd.date_range(
        series.index[-1], periods=horizon + 1, freq=pd.infer_freq(series.index)
    )[1:]
    return pd.DataFrame(
        {
            "observed": series,
            "linear projection": pd.Series(
                intercept + slope * np.arange(len(series), len(series) + horizon),
                index=future,
            ),
        }
    )


def report(df, question, answer, sql, fmt):
    out = BytesIO()
    if fmt == "xlsx":
        with pd.ExcelWriter(out, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Results")
            pd.DataFrame({"Analysis": [question, answer, sql]}).to_excel(
                writer, index=False, sheet_name="Summary"
            )
            for sheet in writer.sheets.values():
                for row in sheet:
                    for cell in row:
                        if cell.data_type == "f":
                            cell.data_type = "s"
    else:
        from reportlab.pdfgen.canvas import Canvas

        pdf = Canvas(out, pagesize=(595, 842))
        y = 790
        for line in [
            "AskMyData",
            question,
            answer,
            sql or "",
            *df.to_string(index=False, max_colwidth=80).splitlines(),
        ]:
            for part in wrap(str(line), 90):
                if y < 45:
                    pdf.showPage()
                    y = 790
                pdf.setFont("Courier", 9)
                pdf.drawString(40, y, part)
                y -= 14
        pdf.save()
    return out.getvalue()
