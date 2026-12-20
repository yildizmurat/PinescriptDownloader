# LangChain NEAR Price & Market Data

A LangChain tool for real-time NEAR price and market data, providing reliable, aggregated market metrics from multiple sources with caching and alerting capabilities.

## Overview

This package provides a LangChain tool that delivers real-time NEAR price data, market metrics, historical trends, and price alerts. Designed for agent applications that need accurate and timely cryptocurrency market intelligence.

## Features

- Real-time NEAR price from multiple sources (CoinGecko, CoinMarketCap, etc.)
- Aggregated market data using median pricing for reliability
- Historical price trends and chart data
- Market cap, volume, supply metrics
- Configurable price alerts with callback support
- Built-in caching to handle rate limits
- Support for NEAR ecosystem tokens
- Pydantic models for type safety and validation

## Installation

Install the package using pip:

```bash
pip install langchain-near-price
```

## Usage

### Basic Usage

```python
from langchain_near_price import NEARPriceTool

# Initialize the tool
near_tool = NEARPriceTool()

# Get current NEAR price
response = near_tool.run()
print(response.price_usd)  # e.g., 7.42
```

### Advanced Usage with Parameters

```python
from langchain_near_price import NEARPriceTool
from pydantic import BaseModel

# Define custom parameters
class NEARPriceParams(BaseModel):
    currency: str = "USD"
    include_history: bool = True
    days: int = 7

# Run with parameters
params = NEARPriceParams(currency="USD", include_history=True, days=30)
response = near_tool.run(params)
```

### Price Alerts

```python
from langchain_near_price import AlertManager, PriceAlert, AlertCondition

# Initialize alert manager
alert_manager = AlertManager()

# Create an alert
alert = PriceAlert(
    id="near_bullish",
    symbol="NEAR",
    condition=AlertCondition.GREATER_THAN,
    threshold=8.0,
    callback_url="https://your-webhook.com/alert",
    enabled=True
)

# Add alert
alert_manager.add_alert(alert)

# Check against current price
current_price = Decimal("8.1")
triggered = alert_manager.check_alerts(current_price)
print(triggered)  # [{'alert_id': 'near_bullish', ...}]
```

### Caching

The tool automatically caches results to avoid rate limiting. You can configure the cache:

```python
from langchain_near_price import PriceCache

# Custom cache with 30-second TTL
cache = PriceCache(ttl_seconds=30, maxsize=500)

# Use with tool (will be handled automatically)
```

## Configuration

Set your API keys in a `.env` file:

```env
COINGECKO_API_KEY=your_coin_gecko_api_key
COINMARKETCAP_API_KEY=your_coin_marketcap_api_key
```

## Documentation

Full documentation is available at: [https://langchain-near-price.readthedocs.io](https://langchain-near-price.readthedocs.io)

## Examples

See the examples directory for complete usage scenarios:
- `examples/basic_usage.py`
- `examples/alerts.py`
- `examples/cli_usage.py`

## Contributing

Contributions are welcome! Please open an issue or submit a pull request.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
