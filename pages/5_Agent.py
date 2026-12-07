"""AeroBrief Lab 4 flight data agent.

AI-assisted: forecast lookup, wind and cloud summaries, chat and tool display.
AI-assisted additions: airport comparison, runway report, integration and layout.
"""

import os
import time
from functools import lru_cache

import pandas as pd
import requests
import streamlit as st

from aviation_data import AIRPORTS, get_forecast, extract_forecast, wind_components
from site_theme import apply_theme, safety_note

st.set_page_config(page_title="AeroBrief | Flight Data Agent", page_icon="✈️", layout="wide")
apply_theme()

st.title("Flight Data Agent")
st.write("Ask about modeled weather forecasts at our training airports.")
safety_note()
st.caption("Explore modeled forecasts with five data tools. Educational use only.")


# Cache weather requests using plain Python, not Streamlit caching.
# This is safe when the AI calls a tool from a worker thread.
@lru_cache(maxsize=32)
def load_weather(lat: float, lon: float, time_block: int) -> dict:
    """Get forecast data, reusing successful requests during a 15-minute block."""
    return get_forecast(lat, lon)


# AI-assisted starter tool: uses the same Open-Meteo data as Lab 3.
def get_airport_forecast(airport: str, hours: int = 12) -> dict:
    """Get hourly forecast rows for an airport such as KATL or Atlanta."""
    airport = airport.strip().lower()
    selected = None
    for name in AIRPORTS:
        if airport and airport in name.lower():
            selected = name
            break

    if selected is None:
        return {"error": "Airport not found", "available_airports": list(AIRPORTS)}

    try:
        location = AIRPORTS[selected]
        payload = load_weather(
            location["lat"], location["lon"], int(time.time() // 900)
        )
        hours = max(1, min(int(hours), 48))
        rows = extract_forecast(payload, hours=hours)
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code == 429:
            return {"error": "Open-Meteo is temporarily rate limiting weather requests."}
        return {"error": "Open-Meteo could not provide a forecast."}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return {"error": "Could not load the weather forecast."}

    # Convert timestamps to strings so Gemini and the results table can read them.
    for row in rows:
        row["Local time"] = str(row["Local time"])

    return {"airport": selected, "source": "Open-Meteo model forecast", "rows": rows}


def get_wind_summary(airport: str, hours: int = 12) -> dict:
    """Find the strongest wind and gust and their forecast times."""
    forecast = get_airport_forecast(airport, hours)
    if "error" in forecast:
        return forecast

    highest_wind = None
    highest_gust = None
    wind_time = None
    gust_time = None

    for row in forecast["rows"]:
        wind = row["Wind (kt)"]
        gust = row["Gust (kt)"]

        if wind is not None and (highest_wind is None or wind > highest_wind):
            highest_wind = wind
            wind_time = row["Local time"]

        if gust is not None and (highest_gust is None or gust > highest_gust):
            highest_gust = gust
            gust_time = row["Local time"]

    return {
        "airport": forecast["airport"],
        "hours_checked": len(forecast["rows"]),
        "highest_wind_kt": highest_wind,
        "wind_time": wind_time,
        "highest_gust_kt": highest_gust,
        "gust_time": gust_time,
    }


def get_cloud_summary(airport: str, hours: int = 12) -> dict:
    """Find average cloud cover and the cloudiest forecast hour."""
    forecast = get_airport_forecast(airport, hours)
    if "error" in forecast:
        return forecast

    total_cloud = 0
    cloud_count = 0
    highest_cloud = None
    cloudiest_time = None

    for row in forecast["rows"]:
        clouds = row["Cloud cover (%)"]
        if clouds is not None:
            total_cloud += clouds
            cloud_count += 1
            if highest_cloud is None or clouds > highest_cloud:
                highest_cloud = clouds
                cloudiest_time = row["Local time"]

    average_cloud = round(total_cloud / cloud_count, 1) if cloud_count else None

    return {
        "airport": forecast["airport"],
        "hours_checked": len(forecast["rows"]),
        "average_cloud_cover_percent": average_cloud,
        "highest_cloud_cover_percent": highest_cloud,
        "cloudiest_time": cloudiest_time,
    }


# AI-assisted extra tool: airport comparison using existing forecast data.
def compare_airports(airport_one: str, airport_two: str, hours: int = 12) -> dict:
    """Compare two training airports over the next requested forecast hours."""
    comparisons = []
    for airport in (airport_one, airport_two):
        forecast = get_airport_forecast(airport, hours)
        if "error" in forecast:
            return {"airport_requested": airport, **forecast}
        rows = forecast["rows"]
        summary = {"Airport": forecast["airport"], "Hours": len(rows)}
        for field, label, operation in (
            ("Wind (kt)", "Maximum wind (kt)", max),
            ("Gust (kt)", "Maximum gust (kt)", max),
            ("Rain chance (%)", "Maximum rain chance (%)", max),
            ("Visibility (sm)", "Minimum visibility (sm)", min),
            ("Cloud cover (%)", "Average cloud cover (%)", lambda values: sum(values) / len(values)),
        ):
            values = [row[field] for row in rows if row.get(field) is not None]
            summary[label] = round(operation(values), 2) if values else None
        comparisons.append(summary)
    return {"airport": "Airport comparison", "source": "Open-Meteo model forecast",
            "rows": comparisons}


# AI-assisted extra tool: runway wind components for a supplied true heading.
def runway_wind_report(airport: str, runway_heading: float, hours: int = 12) -> dict:
    """Estimate hourly headwind and absolute crosswind for a true-north runway heading in degrees."""
    if not 0 <= runway_heading <= 360:
        return {"error": "Runway heading must be between 0 and 360 degrees true."}
    forecast = get_airport_forecast(airport, hours)
    if "error" in forecast:
        return forecast
    rows = []
    for row in forecast["rows"]:
        speed = row.get("Wind (kt)")
        direction = row.get("Wind direction (°)")
        headwind, crosswind = None, None
        if speed is not None and direction is not None:
            headwind, crosswind = wind_components(speed, direction, runway_heading)
        rows.append({
            "Local time": row["Local time"],
            "Runway heading (° true)": runway_heading,
            "Wind (kt)": speed,
            "Wind direction (° true)": direction,
            "Headwind (kt)": round(headwind, 2) if headwind is not None else None,
            "Crosswind (kt)": round(crosswind, 2) if crosswind is not None else None,
        })
    return {"airport": forecast["airport"], "source": forecast["source"],
            "note": "Negative headwind means tailwind; modeled values, not operational advice.",
            "rows": rows}


api_key = os.environ.get("GOOGLE_API_KEY", "")
try:
    api_key = st.secrets.get("GOOGLE_API_KEY", api_key)
except Exception:
    pass

if "flight_agent_messages" not in st.session_state:
    st.session_state.flight_agent_messages = []
if "flight_agent_history" not in st.session_state:
    st.session_state.flight_agent_history = []

if st.button("Clear conversation"):
    st.session_state.flight_agent_messages = []
    st.session_state.flight_agent_history = []
    st.rerun()


def show_steps(steps):
    """Show which tools ran and display their returned data."""
    if not steps:
        return
    # AI-assisted layout: separate actual calls and results into tabs.
    with st.expander("Tools used and results"):
        calls_tab, results_tab = st.tabs(["Agent Steps", "Results"])
        with calls_tab:
            for part in steps:
                if part["kind"] == "call":
                    st.write("Tool called:", part["name"])
        with results_tab:
            for part in steps:
                if part["kind"] != "result":
                    continue
                st.write("Result from:", part["name"])
                content = part["content"]
                if isinstance(content, dict) and isinstance(content.get("rows"), list):
                    st.write(content.get("airport", "Forecast"))
                    frame = pd.DataFrame(content["rows"])
                    st.dataframe(frame, use_container_width=True, hide_index=True)
                    if content.get("note"):
                        st.caption(content["note"])
                    if "Local time" in frame.columns and "Crosswind (kt)" in frame.columns:
                        st.line_chart(frame.set_index("Local time")[["Crosswind (kt)"]])
                elif isinstance(content, dict):
                    st.dataframe(pd.DataFrame([content]), use_container_width=True, hide_index=True)
                else:
                    st.write(content)


for message in st.session_state.flight_agent_messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        show_steps(message.get("steps", []))

question = st.chat_input("Example: Show me the next 6 hours of weather at Atlanta")
if question:
    st.session_state.flight_agent_messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    steps = []
    with st.chat_message("assistant"):
        if not api_key:
            answer = "Add GOOGLE_API_KEY to your local Streamlit Secrets to use the agent."
            st.warning(answer)
        else:
            try:
                from pydantic_ai import Agent
                from pydantic_ai.messages import ToolCallPart, ToolReturnPart
                from pydantic_ai.models.google import GoogleModel
                from pydantic_ai.providers.google import GoogleProvider

                model = GoogleModel(
                    "gemini-3.5-flash-lite", provider=GoogleProvider(api_key=api_key)
                )
                agent = Agent(
                    model,
                    instructions=(
                        "You are AeroBrief's flight data study agent. "
                        "Use the available tools when asked for forecasts, winds or clouds. "
                        "Only discuss modeled data returned by the tools. "
                        "Do not invent weather values or give go/no-go flight advice. "
                        "Use compare_airports for comparisons and runway_wind_report for true-heading wind estimates. "
                        "If asked for a tool that does not exist, say it is not ready."
                    ),
                    tools=[get_airport_forecast, get_wind_summary, get_cloud_summary,
                           compare_airports, runway_wind_report],
                )
                with st.spinner("Checking the forecast..."):
                    result = agent.run_sync(
                        question, message_history=st.session_state.flight_agent_history
                    )

                answer = str(result.output)
                st.session_state.flight_agent_history = result.all_messages()

                for message in result.new_messages():
                    for part in message.parts:
                        if isinstance(part, ToolCallPart):
                            steps.append({"kind": "call", "name": part.tool_name})
                        elif isinstance(part, ToolReturnPart):
                            steps.append({
                                "kind": "result",
                                "name": part.tool_name,
                                "content": part.content,
                            })

                st.markdown(answer)
                show_steps(steps)
            except Exception as error:
                print(f"Agent error: {type(error).__name__}: {error}")
                answer = "The agent couldn't respond. Check your API key or try again."
                st.error(answer)

    st.session_state.flight_agent_messages.append(
        {"role": "assistant", "content": answer, "steps": steps}
    )
