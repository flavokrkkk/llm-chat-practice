import uuid

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt

from app.agent.graph.pipeline import build_graph
from app.agent.graph.state import AgentContext
from app.utils.enums import Node
from tests.unit.agent.helpers import model_calling_tool, run_config


async def test_interrupt_pauses_graph_and_resume_continues_it():
    calls: list[int] = []
    decisions: list[dict] = []

    @tool
    async def create_transfer() -> str:
        """Подготовить перевод."""
        calls.append(1)
        decision = interrupt({"amount": "500.00"})
        decisions.append(decision)
        return f"Решение клиента: {decision}"

    llm = model_calling_tool("create_transfer", final_answer="Перевод выполнен.")
    graph = build_graph(llm=llm, tools=[create_transfer], checkpointer=InMemorySaver())
    config = run_config("chat-1")
    context = AgentContext(
        user_id=uuid.uuid4(), chat_id=uuid.uuid4(), message_id=uuid.uuid4()
    )

    result = await graph.ainvoke(
        {"messages": [HumanMessage("Переведи 500", id="msg-1")]},
        config=config,
        context=context,
    )

    assert "__interrupt__" in result
    assert len(calls) == 1
    assert decisions == []
    assert [m.type for m in result["messages"]] == ["human", "ai"]
    state = await graph.aget_state(config)
    assert state.next == (Node.TOOLS,)

    result = await graph.ainvoke(
        Command(resume={"approved": True}),
        config=config,
        context=context,
    )

    assert len(calls) == 2
    assert decisions == [{"approved": True}]
    assert [m.type for m in result["messages"]] == ["human", "ai", "tool", "ai"]
    assert "approved" in result["messages"][2].content

    state = await graph.aget_state(config)
    assert state.next == ()
