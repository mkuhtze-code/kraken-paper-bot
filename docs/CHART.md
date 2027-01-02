# Asset chart (read only)

The asset screen on each bot page now has two charts and one built-in ruler.
It is still read-only paper data: nothing on this screen can place an order.

## Venue chart: TradingView free embed

The top chart is the free TradingView advanced chart widget. It shows the
venue's own candles and data, not prices made from our ticks. It is labelled
"Venue chart" and "Data from TradingView".

- **Symbol:** mapped from the bot's market and pair. Crypto bots on Binance map
  `BTC/USD` to `BINANCE:BTCUSDT`, and the same for ETH, SOL, XRP, BNB, DOGE,
  ADA and other Binance USDT pairs. Coinbase and Kraken bots map to their venue
  symbols; stocks map to `NASDAQ:` symbols; forex maps to `FX:`.
- **Timeframe:** the bot's own timeframe by default: `15m` -> 15, `1h` -> 60,
  `4h` -> 240, `1d` -> D.
- **Indicators:** the free embed includes the indicator menu, so moving
  averages and the other built-in studies can be added on the widget.
- **Drawing toolbar / measure:** the embed is loaded with the drawing toolbar
  shown (`hide_side_toolbar: false`). In the live check the free embed included
  the **Indicators** menu and **Measure** in the drawing toolbar (the widget
  labels the button `Measure`). The built-in Ruler on our recorded chart below
  is still there for measuring our own recorded bars.
- **Phone:** the widget is 340 px tall and fits a 360 px screen. The **Expand**
  button opens it full screen; **Close full screen** or Esc returns.
- **Limit:** the free TradingView embed does not accept our own bot trade marks
  or overlays. Our entries, stops, take-profit lines and exits are drawn on our
  own recorded chart below, not on the TradingView candles.

## Our recorded chart and bot trade marks

Our original chart stays: real recorded OHLC bars or closes, range tabs
Live/1D/1W/1M/1Y, line/candles, the live tick selector, and the market card.
Live still shows only recorded tick prices, never invented candles.

On this chart the bot's recorded trades are drawn for the pair on screen:

- **Entry:** green triangle for a long, red triangle for a short, at the
  recorded entry time and price.
- **Stop:** amber dashed horizontal line at the recorded stop price. It runs
  from entry to exit for a closed trade, or from entry to the latest recorded
  tick mark for an open position. If a trade has no recorded stop, no stop line
  is drawn.
- **Take profit:** blue dashed horizontal line for an open position when a
  take-profit price is recorded.
- **Exit:** pale circle at the recorded exit time and price. A take-profit exit
  is labelled "Target exit".
- **Tick marks:** small dots at the trade's recorded each-tick prices.
- **Visible range only:** every mark is pinned to its real recorded time. If a
  trade time is outside the visible range it is not drawn at the edge or at a
  wrong place.
- **Toggle and key:** "Show bot marks" is on by default. The small legend lists
  the colours and shapes. A bot with no recorded trades shows the normal empty
  line and no invented markers.

The bot snapshot now carries the recorded `stop_price`, `take_profit` and
`entry_candle` fields the chart needs. Trading logic, risk, fees and the paper
test are unchanged.

## Built-in ruler

The Ruler button on our recorded chart works on a phone and on desktop. Drag
from A to B on the chart. It shows:

- the price at A and B,
- the change in dollars (or price points on forex),
- the change in percent,
- the move as a multiple of ATR(14), computed from the real recorded bars on
  screen, or from the latest market check ATR on the Live tick view. If ATR is
  not available it says "ATR n/a".

This ruler does not read or draw on the TradingView widget. It is the fallback
when the free embed has no Measure tool, and it only uses our recorded chart
data.
