import asyncio
import json
import re
from contextlib import AsyncExitStack
import os
from typing import Any, Dict, Optional
from dotenv import load_dotenv
from google import genai
from mcp import ClientSession, StdioServerParameters, stdio_client
from pathlib import Path
from google.genai import types

load_dotenv()

class HTSClassificationAgent:

    def __init__(self):
        self.client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
        self.model = "gemini-2.5-flash"
        self.session: Optional[ClientSession] = None
        self.exit_stack = AsyncExitStack()
        self.tools = []

    async def connect_mcp(self):
        server_params = StdioServerParameters(command="python3",
                                              args=["-m", "mcp_servers.hts_classification_server"],
                                              cwd=str(Path(__file__).parent.parent))
        stdio_transport = await self.exit_stack.enter_async_context(stdio_client(server_params))
        self.stdio, self.write = stdio_transport
        self.session = await self.exit_stack.enter_async_context(ClientSession(self.stdio, self.write))

        await self.session.initialize()

        response = await self.session.list_tools()
        print(response)
        self.tools = [
            types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name=tool.name,
                        description=tool.description,
                        parameters=tool.inputSchema
                    )
                    for tool in response.tools
                ]
            )
        ]
        print("\nConnected to server with tools:")

    async def cleanup(self):
        """Clean up resources"""
        await self.exit_stack.aclose()

    async def read_resource(self, uri: str) -> str:
        response = await self.session.read_resource(uri)
        return response.contents[0].text if response.contents else ""

    async def call_tool(self, tool_name: str, args: dict) -> str:
        result = await self.session.call_tool(tool_name, args)
        if not result.content:
            return ""   
        # Combine all text content items
        return "\n---\n".join(
            item.text for item in result.content if item.type == "text"
        )

    async def run(self, product_description: str, country_of_origin: str, cost: float, quantity: float) -> Dict[str, Any]:
        """Main Agentic Loop for HTS Classification. Returns structured result dict."""

        SYSTEM_PROMPT = """
        You are a US Customs classification expert. Your job is to:
        1. Classify products under the correct HTS code
        2. Determine the applicable rate of duty based on country of origin
        3. Calculate the import duty

        At the end, you MUST respond with a JSON block in this exact format:
        ```json
        {
          "hts_code": "<10-digit code>",
          "confidence": <0.0-1.0>,
          "rationale": "<brief explanation>",
          "candidate_codes": [{"code": "<code>", "score": <0.0-1.0>, "description": "<desc>"}],
          "duty_rate": {"general": "<rate>", "special": "<rate or null>"},
          "calculation": {"estimated_duty": <number>},
          "evidence_refs": []
        }
        ```
        """

        gri_index = await self.read_resource("gri://index")

        user_message = f"""
        You are an expert in classifying products under the Harmonized Tariff Schedule (HTS) based on their descriptions and country of origin.
        Product Description: {product_description}
        Country of Origin: {country_of_origin}
        Total Cost : {cost}
        Quantity: {quantity}

        Here is the GRI index for reference (use get_gri_rule tool to read specific rules):
        {gri_index}
        """

        contents = [types.Content(role="user", parts=[types.Part.from_text(text=user_message)])]

        response = self.client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                tools=self.tools,
                system_instruction=SYSTEM_PROMPT
            ))

        # Process response and handle tool calls
        while response.candidates[0].content.parts:
            has_function_call = False

            for part in response.candidates[0].content.parts:
                if part.function_call:
                    has_function_call = True
                    tool_name = part.function_call.name
                    tool_args = dict(part.function_call.args)

                    print(f"🔧 Calling '{tool_name}' with {tool_args}")

                    tool_result = await self.call_tool(tool_name, tool_args)

                    # Append assistant response + tool result
                    contents.append(response.candidates[0].content)
                    contents.append(types.Content(
                        role="user",
                        parts=[types.Part.from_function_response(
                            name=tool_name,
                            response={"result": tool_result}
                        )]
                    ))

                    # Get next response
                    response = self.client.models.generate_content(
                        model=self.model,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            tools=self.tools,
                            system_instruction=SYSTEM_PROMPT
                        )
                    )
                    break

            if not has_function_call:
                break

        final_text = response.candidates[0].content.parts[0].text or ""
        return _parse_hts_response(final_text, product_description, country_of_origin, cost, quantity)

def _parse_hts_response(text: str, product_description: str, country_of_origin: str, cost: float, quantity: float) -> Dict[str, Any]:
    """Extract JSON block from Gemini's response text. Falls back to safe defaults."""
    match = re.search(r"```json\s*(.*?)\s*```", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # Try raw JSON anywhere in the text
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    # Safe fallback — orchestrator will route to human_review via low confidence
    return {
        "hts_code": None,
        "confidence": 0.0,
        "rationale": text[:500] if text else "No structured response from HTS agent.",
        "candidate_codes": [],
        "duty_rate": {"general": None},
        "calculation": {"estimated_duty": 0.0},
        "evidence_refs": [],
    }


async def run_hts_classification(
    product_description: str,
    country_of_origin: str,
    cost: float,
    quantity: float,
) -> Dict[str, Any]:
    """Standalone entrypoint used by nodes.py."""
    agent = HTSClassificationAgent()
    try:
        await agent.connect_mcp()
        return await agent.run(
            product_description=product_description,
            country_of_origin=country_of_origin,
            cost=cost,
            quantity=quantity,
        )
    finally:
        await agent.cleanup()


async def main():
    agent = HTSClassificationAgent()
    try:
        await agent.connect_mcp()
        await agent.run(
            product_description="terry cotton towels",
            country_of_origin="Australia",
            cost=10000.00,
            quantity=100
        )
    finally:
        await agent.cleanup()

if __name__ == "__main__":
    asyncio.run(main())
    
