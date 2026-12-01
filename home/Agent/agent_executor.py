from pathlib import Path
from typing import TypedDict, Annotated
import operator
import json
from dotenv import load_dotenv
from .flight_tool import search_flights

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.messages.utils import AnyMessage
from langchain_core.runnables import RunnableConfig
from langchain_groq import ChatGroq

from langgraph.graph import END, START, StateGraph
from langgraph.checkpoint.sqlite import SqliteSaver

from .flight_tool import search_flights


# Exact .env path load karein
env_path = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=env_path, override=True)

# Free Groq LLM define karein
llm = ChatGroq(model="openai/gpt-oss-120b", temperature=0)


class TravelState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    user_query: str
    transport_mode: str
    flight_origin: str
    flight_destination: str
    flight_results: str
    itinerary: str
    llm_calls: int


def flight_agent(state: TravelState):
    if (
        state["transport_mode"].casefold() == "flight"
        and state["flight_origin"]
        and state["flight_destination"]
    ):
        flight_data = json.dumps(
            search_flights(state["flight_origin"], state["flight_destination"]),
            ensure_ascii=False,
        )
    else:
        flight_data = "No route-specific flight search was requested."
    return {
        "flight_results": flight_data,
        "messages": [
            AIMessage(content="Flight results fetched")
        ],
        "llm_calls": state.get("llm_calls", 0) + 1
    }


def itinerary_agent(state: TravelState):
    prompt = f"""
Create a detailed travel itinerary based on the following flight information and user request.
user_query:
{state['user_query']}

flight_results:
{state['flight_results']}
"""
    response = llm.invoke([
        SystemMessage(
            content=(
                "Tum ek travel assistant ho jo detailed itineraries banata hai. "
                "Follow all hard constraints in the user request. If it supplies "
                "a local destination database list, use that list as the strict "
                "allowlist for sightseeing places; never add off-list attractions."
            )
        ),
        HumanMessage(content=prompt)
    ])
    return {
        "itinerary": response.content,
        "messages": [response],
        "llm_calls": state.get("llm_calls", 0) + 1
    }


def final_agent(state: TravelState):
    final_prompt = f"""
Create a detailed, personalized travel plan in Markdown, not a short summary.
Preserve and expand the useful detail from the draft itinerary. Answer in the
same language as the user's request.

If user_query contains a local destination database list, it is the strict
allowlist for all sightseeing places, attractions, and alternatives. Include
only places from that list, keep each place_name's exact spelling, and do not
invent or substitute other places. If the list is insufficient, say so instead
of adding places that are not in it. The images displayed beside places come
from those same database records.

## Trip overview
Include the destination, dates, number of travellers, budget, travel style,
and key assumptions.

## Day-by-day itinerary
Create a ### Day heading for every day of the trip. For each day, give a
practical, ordered plan with morning, afternoon, and evening activities. Include
useful visit-duration and travel-time guidance where possible, meal suggestions,
nearby alternatives, and a realistic pace. Keep enough detail for a traveller
to follow the plan without having to ask what to do next.

## Budget breakdown
Give whole-trip estimates for all travellers, in INR, with one numeric amount
per line (no ranges) using exactly these labels:
- Food: ₹<amount>
- Local transport: ₹<amount>
- Activities and entry fees: ₹<amount>
- Other: ₹<amount>
- Accommodation: ₹<amount>
- Arrival/departure transport: ₹<amount>
Use reasonable estimates and identify them as estimates, not confirmed prices.
Do not include accommodation or arrival/departure transport in any subtotal or
total; those costs are calculated separately from the user's selected hotel
offer and route transport fare.

## Flights and local transport
Summarize available flight information and explain practical local transport
options, including how to get between the day's activities. Do not claim a
booking is confirmed.

## Practical tips
Give useful destination-specific tips about weather, local customs, tickets,
accessibility, and what to carry when relevant.

Use headings and detailed bullets rather than tables. If a detail is unknown,
say so instead of inventing a confirmed price, schedule, or booking.

flights:
{state['flight_results']}

user_query:
{state['user_query']}

itinerary:
{state['itinerary']}
"""
    response = llm.invoke([
        SystemMessage(
            content=(
                "You are a careful, detailed travel planner. Keep every "
                "requested heading, preserve useful itinerary details, and "
                "use structured Markdown bullets. Follow any supplied local "
                "destination database list as a strict allowlist for sightseeing."
            )
        ),
        HumanMessage(content=final_prompt)
    ])
    return {
        "messages": [response],
        "llm_calls": state.get("llm_calls", 0) + 1
    }


# Graph Setup
graph = StateGraph(TravelState)
graph.add_node("flight_agent", flight_agent)
graph.add_node("itinerary_agent", itinerary_agent)
graph.add_node("final_agent", final_agent)

graph.add_edge(START, "flight_agent")
graph.add_edge("flight_agent", "itinerary_agent")
graph.add_edge("itinerary_agent", "final_agent")
graph.add_edge("final_agent", END)


def generate_trip_plan(
    user_query: str,
    thread_id: str = "web_user_1",
    transport_mode: str = "",
    flight_origin: str = "",
    flight_destination: str = "",
) -> str:
    with SqliteSaver.from_conn_string("travel_checkpoints.db") as checkpointer:
        checkpointer.setup()
        app = graph.compile(checkpointer=checkpointer)

        config: RunnableConfig = {
            "configurable": {
                "thread_id": thread_id,
            }
        }

        result = app.invoke(
            {
                "messages": [HumanMessage(content=user_query)],
                "user_query": user_query,
                "transport_mode": transport_mode,
                "flight_origin": flight_origin,
                "flight_destination": flight_destination,
                "flight_results": "",
                "itinerary": "",
                "llm_calls": 0,
            },
            config=config,
        )

        return str(result["messages"][-1].content)


if __name__ == "__main__":
    output = generate_trip_plan("Plan my 3 days Delhi trip", thread_id="user_harsh")
    print("\nFinal Result:\n", output)
