"""AeroBrief Lab 4 agent.

AI-assisted: forecast lookup, wind and cloud summaries, chatbot and tool display.
The two extra tools are reserved for the lab partner.
"""

import pandas as pd
import requests
import streamlit as st

from aviation_data import AIRPORTS, get_forecast, extract_forecast
from site_theme import apply_theme, safety_note
import time
from functools import lru_cache

st.set_page_config(page_title="AeroBrief | Flight Data Agent", page_icon="✈️", layout="wide")
apply_theme()

st.title("Flight Data Agent")
st.write("Ask about modeled weather forecasts at our training airports.")
safety_note()
st.caption("This is a Lab 4 work in progress. Do not use it for real flight decisions.")



@lru_cache(maxsize=32)
def load_weather(lat, lon, time_block):
    return get_forecast(lat, lon)
# This AI-assisted starter tool connects the agent to Lab 3's Open-Meteo data.
def get_airport_forecast(airport: str, hours: int = 12) -> dict:
    """Get the next forecast hours for a training airport such as KATL or Atlanta."""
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
                location["lat"],
                location["lon"],
                int(time.time() // 900))
        rows = extract_forecast(payload, hours=max(1, min(hours, 48)))
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        return {"error": f"{type(e).__name__}: {e}"}

    # Make times text so the tool response can be displayed and sent to Gemini.
    for row in rows:
        row["Local time"] = str(row["Local time"])

    return {"airport": selected, "source": "Open-Meteo model forecast", "rows": rows}


def get_wind_summary(airport: str, hours: int = 12) -> dict:
    """Find the strongest wind and gust and when they happen at an airport."""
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
    """Find average cloud cover and the cloudiest forecast hour for an airport."""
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


# TODO: two extra tools (AI assistance allowed)
# 1. compare_airports(airport_one, airport_two, hours): compare forecasts
# 2. runway_wind_report(airport, runway_heading): calculate runway wind
# Each function needs type hints, a docstring, and comments marking AI help
# Then add them to the agent's tools list below


try:
    api_key = st.secrets.get("GOOGLE_API_KEY", "")
except Exception:
    api_key = ""

if "flight_agent_messages" not in st.session_state:
    st.session_state.flight_agent_messages = []
if "flight_agent_history" not in st.session_state:
    st.session_state.flight_agent_history = []

if st.button("Clear conversation"):
    st.session_state.flight_agent_messages = []
    st.session_state.flight_agent_history = []
    st.rerun()


def show_steps(steps):
    """Display the names and results of tools called by the agent."""
    if not steps:
        return
    with st.expander("Tools used and results"):
        for part in steps:
            if part["kind"] == "call":
                st.write("Tool called:", part["name"])
            else:
                st.write("Result from:", part["name"])
                content = part["content"]
                if isinstance(content, dict) and isinstance(content.get("rows"), list):
                    st.write(content.get("airport", "Forecast"))
                    st.dataframe(pd.DataFrame(content["rows"]), use_container_width=True)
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
            answer = "Add GOOGLE_API_KEY in Streamlit Secrets to use the agent."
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
                        "Use the available tool for forecast information. "
                        "Only discuss modeled data returned by the tool. "
                        "Do not invent weather values or give go/no-go flight advice. "
                        "Use the tools for airport forecasts, wind summaries, or cloud summaries. "
                        "Airport comparisons and runway-specific reports are not ready yet. "
                        "If asked for a tool that does not exist, say it is not ready."
                    ),
                    tools=[get_airport_forecast, get_wind_summary, get_cloud_summary],
                    # NEEDS ADDS: compare_airports, runway_wind_report
                )
                with st.spinner("Checking the forecast..."):
                    result = agent.run_sync(
                        question, message_history=st.session_state.flight_agent_history
                    )
                answer = str(result.output)
                st.session_state.flight_agent_history = result.all_messages()

                # Read the tool calls and returned data from this response.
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
            except Exception as e:
                answer = f"{type(e).__name__}: {e}"
                st.error(answer)

    st.session_state.flight_agent_messages.append(
        {"role": "assistant", "content": answer, "steps": steps}
    )
