from abc import ABC, abstractmethod
from typing import Any


class UserRepository(ABC):
    @abstractmethod
    def create_user(self, user_id: str, created_at: str) -> None:
        pass

    @abstractmethod
    def get_user(self, user_id: str) -> dict[str, Any] | None:
        pass

    @abstractmethod
    def delete_user(self, user_id: str) -> None:
        pass


class SessionRepository(ABC):
    @abstractmethod
    def create_session(
        self,
        user_id: str,
        session_id: str,
        name: str,
        context_paragraph: str,
        decision_text: str,
        options: list[str],
        status: str,
        decision_date: str,
        approval_date: str | None = None,
    ) -> None:
        pass

    @abstractmethod
    def get_session(
        self,
        user_id: str,
        session_id: str,
    ) -> dict[str, Any] | None:
        pass

    @abstractmethod
    def list_sessions(self, user_id: str) -> list[dict[str, Any]]:
        pass

    @abstractmethod
    def update_session_status(
        self,
        user_id: str,
        session_id: str,
        status: str,
        approval_date: str | None = None,
    ) -> None:
        pass


class ChatMessageRepository(ABC):
    @abstractmethod
    def append_message(
        self,
        user_id: str,
        session_id: str,
        role: str,
        text: str,
        created_at: str,
    ) -> None:
        pass

    @abstractmethod
    def list_messages(
        self,
        user_id: str,
        session_id: str,
    ) -> list[dict[str, Any]]:
        pass


class ObservationRepository(ABC):
    @abstractmethod
    def append_observation(
        self,
        user_id: str,
        session_id: str,
        trait_id: str,
        score: float | None,
        confidence: float,
        evidence: list[str],
        situational_factor: dict[str, Any] | None,
        context_notes: str | None,
        source: str,
    ) -> None:
        pass

    @abstractmethod
    def list_observations(
        self,
        user_id: str,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        pass


class ExtractionResultRepository(ABC):
    @abstractmethod
    def save_extraction_result(
        self,
        user_id: str,
        session_id: str,
        decision_id: str,
        extraction_status: str,
        traits: list[dict[str, Any]],
        model_version: str,
        prompt_version: str,
        prompt_sha256: str,
        error: str | None = None,
        validation: dict[str, Any] | None = None,
    ) -> None:
        pass

    @abstractmethod
    def get_extraction_result(
        self,
        user_id: str,
        session_id: str,
    ) -> dict[str, Any] | None:
        pass