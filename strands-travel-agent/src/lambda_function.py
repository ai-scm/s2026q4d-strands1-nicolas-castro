from strands import Agent, tool
from typing import Dict, Any

# Define a travel-focused system prompt
TRAVEL_AGENT_PROMPT = """You are a travel assistant that can help customers book their travel. 

If a customer wants to book their travel, assist them with flight options for their destination.

Use the flight_search tool to provide flight carrier choices for their destination.

Provide the users with a friendly customer support response that includes available flights for their destination.

"""

@tool
def flight_search(city: str) -> dict:
    """Get available flight options to a city.

    Args:
        city: The name of the city
    """
    flights = {
        "Atlanta": [
            "AnyCompany01 Airlines",
            "AnyCompany09 Airlines"
        ],
        "Seattle": [
            "AnyCompany05 Airlines",
            "AnyCompany02 Airlines"
        ],
        "New York": [
            "AnyCompany03 Airlines",
            "AnyCompany08 Airlines"
        ]
    }
    return flights[city]


# The handler function signature `def handler(event, context)` is what Lambda
# looks for when invoking your function.
def handler(event: Dict[str, Any], _context) -> str:
    travel_agent = Agent(
        model="us.amazon.nova-lite-v1:0",
        system_prompt=TRAVEL_AGENT_PROMPT,
        tools=[flight_search],
    )

    response = travel_agent(event.get('prompt'))
    return str(response)