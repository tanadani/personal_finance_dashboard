import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from utils import (get_db_connection, get_currency, generate_full_log, generate_net_worth,
                   apply_monthly_xaxis, monthly_rows, year_to_date, change_badge,
                   trailing_savings_rate, liquid_change)

conn = get_db_connection()
c = conn.cursor()

CUR = get_currency()

# title
st.title('Analytics')

# generating full data using utils function (randomize mode is applied inside)
full_data = generate_full_log(c)

if full_data.empty:
    st.info("No data yet. Add monthly positions and income on the **Data Insert** page to see analytics.")
    st.stop()

# --- LIQUID ASSETS & LOCKED PENSION ---

net_worth = generate_net_worth(c, full_data)
latest = net_worth.iloc[-1]

col1, col2 = st.columns(2)
with col1:
    # pension snapshots are sporadic, so the month-over-month delta tracks the
    # liquid side only — the last two months of actual position data
    _, mom_change, mom_pct = liquid_change(full_data)  # shared with the Home page
    if mom_change is not None:
        st.metric("Liquid Assets", f"{CUR}{latest['liquid']:,.0f}",
                  f"{CUR}{mom_change:+,.0f} ({mom_pct:+.1%}) vs last month")
    else:
        st.metric("Liquid Assets", f"{CUR}{latest['liquid']:,.0f}")
with col2:
    st.metric("Locked Pension", f"{CUR}{latest['pension']:,.0f}")

st.caption(
    "Pension money is tracked separately and stays excluded from the "
    "spendable-asset and runway figures on this and other pages."
)

# --- CHARTS ---

# overall savings chart

st.subheader('Cumulative Savings and Returns')

full_data["total"] = full_data["cumulative_capital_gains"] + full_data["cumulative_savings"]

fig = px.area(full_data, x='date', y=['cumulative_capital_gains', 'cumulative_savings'])
fig.for_each_trace(
    lambda t: t.update(
        name={
            "cumulative_capital_gains": "Capital Gains",
            "cumulative_savings": "Savings"
        }[t.name]
    )
)
fig.add_trace(
    go.Scatter(
        x=full_data["date"],
        y=full_data["total"],
        mode="lines",
        name="Total",
        line=dict(width=3, color="black")
    )
)
fig.update_layout(xaxis_title=None, yaxis_title=None)
apply_monthly_xaxis(fig, len(full_data))
st.plotly_chart(fig)

# monthly savings and capital gain chart
st.subheader('Monthly Savings and Returns')
focus_view = st.toggle(
    'Focus view (clip outlier months)',
    help="Caps the y-axis so smaller months are readable. Bars that get "
         "clipped are labeled with their real value.",
    key='monthly_savings_focus'
)

# exclude the first month — its "savings" is the opening balances flowing in,
# which belongs in the cumulative chart above but would dwarf the monthly bars
monthly_data = monthly_rows(full_data)

fig2 = px.bar(
    monthly_data,
    x='date',
    y=['capital_gain', 'savings']
)

fig2.update_layout(barmode="relative")
fig2.for_each_trace(
    lambda t: t.update(
        name={"capital_gain": "Capital Gains", "savings": "Savings"}.get(t.name, t.name)
    )
)
fig2.add_trace(
    go.Scatter(
        x=monthly_data['date'],
        y=monthly_data['total_savings'],
        mode='lines+markers',
        name='Total Savings', line_color='blue'
    )
)
fig2.update_layout(xaxis_title=None, yaxis_title=None)
apply_monthly_xaxis(fig2, len(monthly_data))

if focus_view:
    pos_stack = monthly_data[['capital_gain', 'savings']].clip(lower=0).sum(axis=1)
    neg_stack = monthly_data[['capital_gain', 'savings']].clip(upper=0).sum(axis=1)

    # base the clip range on the 5th-95th percentile of typical months so a
    # handful of bonus/first-month spikes don't stretch the axis
    y_low, y_high = np.percentile(pd.concat([pos_stack, neg_stack]), [10, 90])
    y_low, y_high = min(y_low, 0), max(y_high, 0)
    pad = (y_high - y_low) * 0.15 or 1
    y_min, y_max = y_low - pad, y_high + pad
    fig2.update_layout(yaxis=dict(range=[y_min, y_max]))

    for date, top, bottom in zip(monthly_data['date'], pos_stack, neg_stack):
        if top > y_max:
            fig2.add_annotation(x=date, y=y_max, yshift=12, text=f"{CUR}{top:,.0f}",
                                 showarrow=False, font=dict(size=10))
        if bottom < y_min:
            fig2.add_annotation(x=date, y=y_min, yshift=-12, text=f"{CUR}{bottom:,.0f}",
                                 showarrow=False, font=dict(size=10))

st.plotly_chart(fig2)

# typical month over the trailing year
#
# Median rather than mean: bonus months and one-off market swings pull an
# average away from what a normal month looks like, and "what does a typical
# month add?" is the question this figure is meant to answer. Runs off the same
# first-month-excluded frame as the chart above, so the opening balances don't
# count as a month of saving.
trailing = monthly_data.tail(12)

if trailing.empty:
    st.info("Not enough months recorded yet to show a typical month.")
else:
    median_total = trailing['total_savings'].median()
    window = f"{trailing['date'].iloc[0]:%b %Y} – {trailing['date'].iloc[-1]:%b %Y}"

    st.metric(f"Median Monthly Total Savings ({len(trailing)}m)", f"{CUR}{median_total:,.0f}")
    st.caption(
        f"Median of savings + capital gains across {window}. "
        "Median, not average, so a single bonus or a sharp market month doesn't "
        "distort what a normal month looks like."
        + ("" if len(trailing) == 12 else
           f" Only {len(trailing)} month(s) of data available so far, not a full year.")
    )

# savings rate
#
# Share of take-home income kept each month. Savings only — capital gains are
# left out so this tracks habits, not the market. Monthly bars are noisy
# (bonus months, one-off purchases), so a rolling 12-month line sits on top:
# 12 months of savings over 12 months of income, a ratio of totals, so a big
# bonus month counts by its size rather than as one month in twelve.
st.subheader('Savings Rate')

rate_data = monthly_data.copy()
rate_data['savings_rate'] = rate_data['savings'] / rate_data['income'].replace(0, np.nan)
rate_data['savings_rate_12m'] = (rate_data['savings'].rolling(12).sum()
                                 / rate_data['income'].rolling(12).sum().replace(0, np.nan))

if rate_data['savings_rate'].notna().any():
    fig_rate = go.Figure()
    fig_rate.add_trace(go.Bar(
        x=rate_data['date'], y=rate_data['savings_rate'], name='Monthly',
        marker_color=np.where(rate_data['savings_rate'] < 0, '#d6452a', '#2a78d6'),
        hovertemplate='%{x|%b %Y}: %{y:.1%}<extra></extra>',
    ))
    if rate_data['savings_rate_12m'].notna().any():
        fig_rate.add_trace(go.Scatter(
            x=rate_data['date'], y=rate_data['savings_rate_12m'], mode='lines',
            name='Rolling 12 months', line=dict(color='#d6782a', width=3),
            hovertemplate='%{x|%b %Y}: %{y:.1%}<extra></extra>',
        ))
    fig_rate.update_layout(yaxis_tickformat=".0%", xaxis_title=None,
                           yaxis_title='Share of income saved', legend_title=None)
    apply_monthly_xaxis(fig_rate, len(rate_data))
    st.plotly_chart(fig_rate)

    rate_12m, rate_rows = trailing_savings_rate(full_data)
    if rate_12m is not None:
        st.metric(f"Savings Rate ({len(rate_rows)}m)", f"{rate_12m:.1%}")
    st.caption(
        "Savings ÷ take-home income. Capital gains and pension contributions are not "
        "counted. The rolling line starts once 12 months of data exist."
    )

# monthly expenses

st.subheader('Monthly Expenses')
fig3 = px.bar(full_data, x='date', y='expenses')
# 5-month rolling average of expenses
expenses_rolling = full_data['expenses'].rolling(5).mean()
fig3.add_trace(
    go.Scatter(
        x=full_data['date'],
        y=expenses_rolling,
        mode='lines',
        name='5-Month Rolling Avg',
        line=dict(color='red', dash='dash')
    )
)
fig3.update_layout(xaxis_title=None, yaxis_title=f'Amount ({CUR})')
apply_monthly_xaxis(fig3, len(full_data))
st.plotly_chart(fig3)

# monthly returns

st.subheader('Monthly Returns')
full_data['monthly_returns'] = full_data['capital_gain'] / full_data['start_value'].replace(0, np.nan)
fig4 = px.bar(full_data, x='date', y='monthly_returns')
fig4.update_layout(yaxis_tickformat=".0%", xaxis_title=None, yaxis_title='Return %')
apply_monthly_xaxis(fig4, len(full_data))
st.plotly_chart(fig4)

# --- CURRENT FISCAL YEAR SUMMARY ---

st.title('Current Fiscal Year')

today = pd.Timestamp.today()
current_fy_start = pd.Timestamp(year=today.year, month=1, day=1)
current_fy_end = pd.Timestamp(year=today.year + 1, month=1, day=1)

# this year so far, and the same months of last year to compare against
# (shared with the Home page, so both show identical figures)
current_fy_data, prev_period, prev_label = year_to_date(full_data, today)

if current_fy_data.empty:
    st.info(f"No data available for {current_fy_start.strftime('%b %Y')} – {current_fy_end.strftime('%b %Y')}.")
else:
    current_fy_income_savings = current_fy_data['savings'].sum()
    current_fy_capital_gain = current_fy_data['capital_gain'].sum()
    current_fy_total_savings = current_fy_income_savings + current_fy_capital_gain
    current_fy_expenses = current_fy_data['expenses'].sum()

    # badges: % change vs the same months last year, or the money change when
    # last year's figure was zero or negative; none without a previous period
    prev_income_savings = prev_period['savings'].sum() if prev_label else None
    prev_total_savings = (prev_income_savings + prev_period['capital_gain'].sum()
                          if prev_label else None)
    prev_expenses = prev_period['expenses'].sum() if prev_label else None

    current_fy_twr = (1 + current_fy_data['monthly_returns'].fillna(0)).prod() - 1

    st.subheader(f"{current_fy_start.strftime('%b %Y')} – {current_fy_end.strftime('%b %Y')}")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Savings", f"{CUR}{current_fy_total_savings:,.0f}",
                change_badge(current_fy_total_savings, prev_total_savings, prev_label))
    col2.metric("From Income", f"{CUR}{current_fy_income_savings:,.0f}",
                change_badge(current_fy_income_savings, prev_income_savings, prev_label))
    col3.metric("From Capital Gains", f"{CUR}{current_fy_capital_gain:,.0f}", f"{current_fy_twr:.1%} time-weighted return")
    # inverse: rising expenses show red, falling show green
    col4.metric("Total Expenses", f"{CUR}{current_fy_expenses:,.0f}",
                change_badge(current_fy_expenses, prev_expenses, prev_label),
                delta_color="inverse")

# --- PREVIOUS FISCAL YEAR SUMMARY ---

st.title('Previous Fiscal Year')

fy_end = pd.Timestamp(year=today.year, month=1, day=1)
fy_start = pd.Timestamp(year=today.year - 1, month=1, day=1)

fy_data = full_data[(full_data['date'] >= fy_start) & (full_data['date'] < fy_end)]

if fy_data.empty:
    st.info(f"No data available for {fy_start.strftime('%b %Y')} – {fy_end.strftime('%b %Y')}.")
else:
    fy_income_savings = fy_data['savings'].sum()
    fy_capital_gain = fy_data['capital_gain'].sum()
    fy_total_savings = fy_income_savings + fy_capital_gain
    fy_expenses = fy_data['expenses'].sum()

    fy_twr = (1 + fy_data['monthly_returns'].fillna(0)).prod() - 1

    st.subheader(f"{fy_start.strftime('%b %Y')} – {fy_end.strftime('%b %Y')}")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Savings", f"{CUR}{fy_total_savings:,.0f}")
    col2.metric("From Income", f"{CUR}{fy_income_savings:,.0f}")
    col3.metric("From Capital Gains", f"{CUR}{fy_capital_gain:,.0f}", f"{fy_twr:.1%} time-weighted return")
    col4.metric("Total Expenses", f"{CUR}{fy_expenses:,.0f}")
