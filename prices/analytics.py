from datetime import timedelta
from io import BytesIO

import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from django.utils import timezone
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import PathPatch
from matplotlib.path import Path


def frame_for(observations):
    rows = [
        {
            'id': item.pk,
            'time': item.observed_at,
            'price': float(item.price)
            if item.price is not None and not item.quality_note
            else None,
        }
        for item in observations
    ]
    frame = pd.DataFrame(rows, columns=['id', 'time', 'price'])
    if not frame.empty:
        frame['time'] = pd.to_datetime(frame['time'], utc=True)
        frame['price'] = pd.to_numeric(frame['price'], errors='coerce')
        frame = frame.sort_values(['time', 'id'])
    return frame


def summarize(observations):
    frame = frame_for(observations)
    valid = frame.dropna(subset=['price'])
    if valid.empty:
        return {
            'count': 0,
            'minimum': None,
            'maximum': None,
            'mean': None,
            'change': None,
            'change_percent': None,
        }
    prices = valid['price']
    change = float(prices.iloc[-1] - prices.iloc[0]) if len(prices) > 1 else None
    return {
        'count': len(prices),
        'minimum': float(prices.min()),
        'maximum': float(prices.max()),
        'mean': float(prices.mean()),
        'change': change,
        'change_percent': change / float(prices.iloc[0]) * 100 if change is not None else None,
    }


def price_segments(frame):
    """Break the curve at observations without a reliable price."""
    valid = frame['price'].notna()
    breaks = ~valid
    for _, segment in frame[valid].groupby(breaks.cumsum()):
        yield segment


def time_axis(ax, frame, window, compact):
    tz = timezone.get_current_timezone()
    if window:
        start, end = window
        days = (end - start).days
        count = 3 if compact else (7 if days == 7 else 6)
        ticks = [
            start + timedelta(days=round(i * (days - 1) / (count - 1)), hours=12)
            for i in range(count)
        ]
        ax.set_xticks(ticks, [tick.strftime('%d.%m') for tick in ticks])
        ax.set_xlim(start, end)
        return
    start, end = frame['time'].iloc[[0, -1]].dt.tz_convert(tz)
    span = end - start
    if span < timedelta(seconds=2):
        ax.set_xlim(start - timedelta(minutes=1), end + timedelta(minutes=1))
        ax.set_xticks([start], [start.strftime('%H:%M:%S')])
        return
    count = min(3 if compact else 5, int(span.total_seconds()) + 1)
    ticks = [start + span * i / (count - 1) for i in range(count)]
    if start.date() == end.date():
        fmt = '%H:%M:%S' if span < timedelta(minutes=count) else '%H:%M'
    elif span < timedelta(days=count):
        fmt = '%d.%m\n%H:%M'
    else:
        fmt = '%d.%m.%y' if end.year != start.year else '%d.%m'
    ax.set_xticks(ticks, [tick.strftime(fmt) for tick in ticks])
    ax.set_xlim(start, end)


def price_axis(ax, prices):
    levels = sorted(prices.unique())
    low, high = levels[0], levels[-1]
    span = high - low
    if len(levels) > 5 or any(b - a < span * 0.15 for a, b in zip(levels, levels[1:])):
        levels = [low + span * i / 4 for i in range(5)]
    labels = [f'{price:.2f} ₽'.replace('.', ',') for price in levels]
    ax.set_yticks(levels, labels)
    padding = span * 0.14 if span else 1
    ax.set_ylim(low - padding, high + padding)


def smooth_path(times, values):
    """Cubic Bezier segments with horizontal tangents and no overshoot."""
    vertices = [(times[0], values[0])]
    for i in range(1, len(times)):
        x0, x1 = times[i - 1], times[i]
        dx = (x1 - x0) / 3
        vertices.extend([(x0 + dx, values[i - 1]), (x1 - dx, values[i]), (x1, values[i])])
    return Path(vertices, [Path.MOVETO] + [Path.CURVE4] * (len(vertices) - 1))


def draw_glow(ax, times, prices):
    """Fade with distance below the curve, without painting across gaps."""
    start, end = times[0], times[-1]
    if start == end:
        return
    low, high = ax.get_ylim()
    width = max(2, round(1080 * (end - start) / np.ptp(ax.get_xlim())))
    x = start + (np.arange(width) + 0.5) * (end - start) / width
    i = np.searchsorted(times, x, side='right').clip(1, len(times) - 1)
    span = times[i] - times[i - 1]
    t = np.divide(x - times[i - 1], span, out=np.zeros_like(x), where=span > 0)
    curve = prices[i - 1] + (prices[i] - prices[i - 1]) * t**2 * (3 - 2 * t)
    y = np.linspace(low, high, 320)[:, None]
    distance = (curve - y) / (high - low)
    rgba = np.empty((len(y), width, 4), dtype=np.float32)
    rgba[:, :, :3] = (0.03, 0.75, 0.49)
    rgba[:, :, 3] = np.where(distance >= 0, 0.38 * np.exp(-6 * distance), 0)
    ax.imshow(rgba, extent=(start, end, low, high), origin='lower', aspect='auto', zorder=1)


def draw_curve(ax, times, prices):
    draw_glow(ax, times, prices)
    ax.add_patch(
        PathPatch(
            smooth_path(times, prices),
            facecolor='none',
            edgecolor='#187458',
            linewidth=2.3,
            capstyle='round',
            joinstyle='round',
            zorder=2,
        )
    )


def chart_png(observations, *, window=None, compact=False, zoomed=False, points=None):
    frame = frame_for(observations)
    size = (3.6, 2.45) if compact else (7.2, 3.04)
    figure = Figure(figsize=size, dpi=150, layout='constrained', facecolor='white')
    prices = frame['price'].dropna()
    if not prices.empty:
        ax = figure.subplots()
        time_axis(ax, frame, None if zoomed else window, compact)
        price_axis(ax, prices)
        for segment in price_segments(frame):
            times = mdates.date2num(segment['time'].to_numpy())
            values = segment['price'].to_numpy()
            if len(segment) > 1:
                draw_curve(ax, times, values)
            ax.plot(
                times,
                values,
                'o',
                color='#187458',
                markersize=4.5 if compact else 4,
                markeredgecolor='white',
                markeredgewidth=0.6,
                zorder=3,
                clip_on=False,
            )
        ax.grid(axis='y', color='#e2e8eb', linewidth=0.8)
        ax.tick_params(length=0, pad=8, labelsize=10 if compact else 9.5, colors='#485e6d')
    else:
        ax = figure.subplots()
        ax.set_axis_off()
        ax.text(
            0.5, 0.5, 'Нет наблюдений цены', transform=ax.transAxes, ha='center', color='#52616b'
        )
    ax.spines[:].set_visible(False)
    buffer = BytesIO()
    FigureCanvasAgg(figure).print_png(buffer)
    if points is not None and not prices.empty:
        # После отрисовки известны точные границы осей с учетом подписей.
        valid = frame.loc[prices.index]
        times = mdates.date2num(valid['time'].to_numpy())
        coords = ax.transData.transform(np.column_stack((times, prices)))
        width, height = figure.canvas.get_width_height()
        for (x, y), row in zip(coords, valid.itertuples(), strict=True):
            points.append(
                {
                    'x': round(x / width, 7),
                    'y': round(1 - y / height, 7),
                    'time': timezone.localtime(row.time).strftime('%d.%m.%Y, %H:%M:%S'),
                    'price': f'{row.price:.2f}'.replace('.', ','),
                }
            )
    return buffer.getvalue()
