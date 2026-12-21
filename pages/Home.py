import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from utils import (get_db_connection, get_currency, generate_full_log, generate_net_worth,
                   generate_pension_log, monthly_rows, year_to_date, change_badge,
                   savings_rates, liquid_change)

PENSION_STALE_MONTHS = 6  # a pension snapshot older than this gets a reminder

conn = get_db_connection()
c = conn.cursor()

CUR = get_currency()

st.title("Personal Finance Dashboard")

# --- First-run guidance ---
counts = conn.execute(
    "SELECT (SELECT COUNT(*) FROM monthly_logs) + (SELECT COUNT(*) FROM salary_logs)"
).fetchone()[0]

if counts == 0:
    st.write(
        "Track your savings, investments, expenses, travel, and retirement outlook — "
        "all stored locally on your machine."
    )
    st.info(
        "👋 **Welcome!** Your dashboard is empty.\n\n"
        "1. Open the **Data Insert** page in the left sidebar.\n"
        "2. Add your monthly **income** and your account **positions** "
        "(inflows, outflows, end value).\n"
        "3. The **Analytics**, **Investments**, and **Projections** pages will "
        "populate automatically.\n\n"
        "Use the **Travels** page any time to track trip costs. Brokerage analytics "
        "can be enabled under **⚙️ Settings** in the sidebar."
    )
    st.stop()

# Every figure below comes from the same shared calculations as Analytics, so
# the two pages can't disagree. Data-quality warnings are left to Analytics.
full_data = generate_full_log(c, warn=False)

today = pd.Timestamp.today()
expected_month = (today.replace(day=1) - pd.DateOffset(months=1)).normalize()

# --- Is the data up to date? ---
if full_data.empty:
    st.info("Add both your monthly **income** and account **positions** on the "
            "**Data Insert** page to see a summary here.")
    st.stop()

last_logged = full_data['date'].max()
missing = (expected_month.year - last_logged.year) * 12 + expected_month.month - last_logged.month
if missing > 0:
    st.warning(f"Last month logged: **{last_logged:%B %Y}** — {missing} month(s) missing. "
               "Add them on the **Data Insert** page.")
else:
    st.caption(f"Up to date — last month logged: {last_logged:%B %Y}.")

pensions = generate_pension_log(c)
if not pensions.empty:
    latest_snaps = pensions.groupby('provider')['date'].max()
    stale_cutoff = today.replace(day=1).normalize() - pd.DateOffset(months=PENSION_STALE_MONTHS)
    stale = latest_snaps[latest_snaps < stale_cutoff]
    if not stale.empty:
        listed = ", ".join(f"{p} ({d:%b %Y})" for p, d in stale.items())
        st.warning(f"Pension snapshot older than {PENSION_STALE_MONTHS} months: {listed}. "
                   "Log a fresh one on the **Pension** page.")

# --- Headline figures ---
net_worth = generate_net_worth(c, full_data)
latest = net_worth.iloc[-1]
_, mom_change, mom_pct = liquid_change(full_data)
rates = savings_rates(full_data)

months = monthly_rows(full_data)
recent = months.tail(12)

col1, col2, col3, col4 = st.columns(4)
col1.metric("Liquid Assets", f"{CUR}{latest['liquid']:,.0f}",
            f"{CUR}{mom_change:+,.0f} ({mom_pct:+.1%}) vs last month"
            if mom_change is not None else None)
col2.metric("Locked Pension", f"{CUR}{latest['pension']:,.0f}")
# base salary rate as the figure, the incl.-bonus rate as a plain grey line
# under it (no arrow or colour: it's a second reading, not a change)
col3.metric(f"Base Savings Rate ({len(rates['rows'])}m)",
            f"{rates['base']:.1%}" if rates['base'] is not None else "—",
            f"{rates['overall']:.1%} incl. bonus" if rates['overall'] is not None else None,
            delta_color="off", delta_arrow="off",
            help="Share of your usual salary saved in regular months, and below it the "
                 "rate with bonus months included. Capital gains and pension "
                 "contributions are not counted.")
if not recent.empty:
    last_expenses = recent['expenses'].iloc[-1]
    avg_expenses = recent['expenses'].mean()
    col4.metric(f"Expenses ({recent['date'].iloc[-1]:%b %Y})", f"{CUR}{last_expenses:,.0f}",
                f"{last_expenses / avg_expenses - 1:+.1%} vs {len(recent)}m average"
                if avg_expenses > 0 else None,
                delta_color="inverse")
else:
    col4.metric("Expenses", "—")

# --- Liquid assets, last 12 months ---
trend = full_data.tail(13)  # 13 points = 12 month-on-month steps
if len(trend) >= 2:
    fig = go.Figure(go.Scatter(
        x=trend['date'], y=trend['end_value'], mode='lines+markers',
        line=dict(color='#2a78d6', width=2.5), fill='tozeroy',
        fillcolor='rgba(42,120,214,0.10)',
        hovertemplate=f'%{{x|%b %Y}}: {CUR}%{{y:,.0f}}<extra></extra>',
    ))
    low, high = trend['end_value'].min(), trend['end_value'].max()
    pad = (high - low) * 0.15 or high * 0.05 or 1
    fig.update_layout(height=200, margin=dict(l=0, r=0, t=10, b=0), showlegend=False,
                      yaxis=dict(range=[low - pad, high + pad], tickprefix=CUR),
                      xaxis=dict(tickformat='%b %y'))
    st.caption("Liquid assets, last 12 months")
    st.plotly_chart(fig, config={'displayModeBar': False})

# --- This year so far ---
current, previous, prev_label = year_to_date(full_data, today)
if not current.empty:
    first, last = current['date'].min(), current['date'].max()
    span = f"{first:%b}" if first == last else f"{first:%b}–{last:%b}"
    st.subheader(f"{today.year} so far ({span})")

    savings, gains, expenses = (current['savings'].sum(), current['capital_gain'].sum(),
                                current['expenses'].sum())
    prev = (lambda col: previous[col].sum()) if prev_label else (lambda col: None)
    prev_total = (prev('savings') + prev('capital_gain')) if prev_label else None

    y1, y2, y3 = st.columns(3)
    y1.metric("Total Savings", f"{CUR}{savings + gains:,.0f}",
              change_badge(savings + gains, prev_total, prev_label))
    y2.metric("From Income", f"{CUR}{savings:,.0f}",
              change_badge(savings, prev('savings'), prev_label))
    y3.metric("Total Expenses", f"{CUR}{expenses:,.0f}",
              change_badge(expenses, prev('expenses'), prev_label), delta_color="inverse")

st.page_link("pages/Analytics.py", label="Full breakdown on Analytics", icon="📊")
