from abc import ABC, abstractmethod

from decision_mirror.common.models import (
    DecisionRecord,
    ExtractionResult,
    TraitObservation,
)


class UserRepository(ABC):
    @abstractmethod
    def create_user(self, user_id: str, created_at: str) -> None:
        pass

    @abstractmethod
    def user_exists(self, user_id: str) -> bool:
        pass

    @abstractmethod
    def delete_user(self, user_id: str) -> None:
        pass


class SessionRepository(ABC):
    @abstractmethod
    def create_session(
        self,
        user_id: str,
        decision_id: str,
        session_id: str,
        decision_text: str,
        decision_date: str,
        approval_date: str | None,
        status: str,
        prompt_version: str,
        prompt_sha256: str,
        model_version: str,
        advisor_top_choice_approved: bool | None,
        synthetic: bool,
    ) -> None:
        pass

    @abstractmethod
    def get_session(self, user_id: str, decision_id: str) -> DecisionRecord | None:
        pass

    @abstractmethod
    def list_sessions(self, user_id: str) -> list[DecisionRecord]:
        pass

    @abstractmethod
    def update_session_status(
        self,
        user_id: str,
        decision_id: str,
        status: str,
        approval_date: str | None,
    ) -> None:
        pass


class ChatMessageRepository(ABC):
    @abstractmethod
    def append_chat_message(
        self,
        user_id: str,
        session_id: str,
        message_id: str,
        role: str,
        text: str,
        created_at: str,
    ) -> None:
        pass

    @abstractmethod
    def list_chat_messages(self, user_id: str, session_id: str) -> list[dict]:
        pass


class ObservationRepository(ABC):
    @abstractmethod
    def append_observation(
        self,
        user_id: str,
        extraction_result_id: str | None,
        quiz_response_id: str | None,
        observation: TraitObservation,
        created_at: str,
    ) -> None:
        pass

    @abstractmethod
    def list_decision_observations(
        self,
        user_id: str,
        decision_id: str,
    ) -> list[TraitObservation]:
        pass

    @abstractmethod
    def list_quiz_observations(
        self,
        user_id: str,
        quiz_response_id: str,
    ) -> list[TraitObservation]:
        pass

    @abstractmethod
    def list_user_observations(
        self,
        user_id: str,
    ) -> list[TraitObservation]:
        pass


class ExtractionResultRepository(ABC):
    @abstractmethod
    def save_extraction_result(
        self,
        user_id: str,
        decision_id: str,
        result: ExtractionResult,
    ) -> None:
        pass

    @abstractmethod
    def get_extraction_result(
        self,
        user_id: str,
        decision_id: str,
    ) -> ExtractionResult | None:
        pass
