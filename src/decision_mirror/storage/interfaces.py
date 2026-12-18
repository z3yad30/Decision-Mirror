from abc import ABC, abstractmethod

from decision_mirror.common.models import (
    DecisionEmbedding,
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
        retry_flag: bool,
        synthetic: bool,
        name: str | None = None,
        context_paragraph: str | None = None,
        options: list[str] | None = None,
        client_tz: str | None = None,
        local_date: str | None = None,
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

    @abstractmethod
    def update_session_flags(
        self,
        user_id: str,
        decision_id: str,
        retry_flag: bool | None = None,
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
        prompt_version: str | None = None,
        prompt_sha256: str | None = None,
        model_version: str | None = None,
        provider: str | None = None,
    ) -> None:
        pass

    @abstractmethod
    def list_chat_messages(self, user_id: str, session_id: str) -> list[dict]:
        pass

    @abstractmethod
    def save_advice_reading(
        self,
        user_id: str,
        reading_id: str,
        session_id: str,
        chat_message_id: str,
        pattern: str,
        tension: str,
        ranking_json: str,
        ranking_status: str,
        basis_json: str,
        payload_json: str,
        advisor_prompt_version: str | None,
        advisor_prompt_sha256: str | None,
        ranker_prompt_version: str | None,
        ranker_prompt_sha256: str | None,
        model_version: str | None,
        created_at: str,
        provider: str | None = None,
        ranker_provider: str | None = None,
    ) -> None:
        """Keep one reading with the evidence it was built from."""
        pass

    @abstractmethod
    def get_advice_reading_for_message(
        self, user_id: str, chat_message_id: str
    ) -> dict | None:
        """The reading stored for one chat message, if there is one."""
        pass

    @abstractmethod
    def list_advice_readings(self, user_id: str, session_id: str) -> list[dict]:
        """Every reading of one session, oldest first."""
        pass

    @abstractmethod
    def update_advice_ranking(
        self,
        user_id: str,
        reading_id: str,
        ranking_json: str,
        ranking_status: str,
        ranker_prompt_version: str | None,
        ranker_prompt_sha256: str | None,
        ranker_provider: str | None = None,
    ) -> None:
        """Replace the ranking of a reading that already exists."""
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


class QuizResponseRepository(ABC):
    @abstractmethod
    def save_quiz_response(
        self,
        user_id: str,
        quiz_response_id: str,
        question_id: str,
        selected_answer: str,
        created_at: str | None = None,
    ) -> None:
        pass

    @abstractmethod
    def list_quiz_responses(self, user_id: str) -> list[dict]:
        pass


class ExtractionResultRepository(ABC):
    @abstractmethod
    def save_extraction_result(
        self,
        user_id: str,
        decision_id: str,
        result: ExtractionResult,
        provider: str | None = None,
        created_at: str | None = None,
    ) -> None:
        pass

    @abstractmethod
    def get_extraction_result(
        self,
        user_id: str,
        decision_id: str,
    ) -> ExtractionResult | None:
        pass


class EmbeddingRepository(ABC):
    @abstractmethod
    def save_embedding(self, embedding: DecisionEmbedding) -> None:
        pass

    @abstractmethod
    def get_embeddings(
        self,
        user_id: str,
        model_version: str,
    ) -> list[DecisionEmbedding]:
        pass

    @abstractmethod
    def list_approved_without_embedding(
        self,
        user_id: str,
        model_version: str,
    ) -> list[DecisionRecord]:
        pass


class PasswordRepository(ABC):
    @abstractmethod
    def set_password_hash(self, user_id: str, password_hash: str) -> None:
        pass

    @abstractmethod
    def get_password_hash(self, user_id: str) -> str | None:
        pass


class AuthRepository(PasswordRepository):
    @abstractmethod
    def create_account(
        self, user_id: str, email: str, password_hash: str, created_at: str
    ) -> None:
        pass

    @abstractmethod
    def get_account_by_email(self, email: str) -> dict | None:
        pass

    @abstractmethod
    def save_auth_session(
        self,
        token: str,
        user_id: str,
        expires_at: str,
        issued_at: str | None = None,
    ) -> None:
        pass

    @abstractmethod
    def get_auth_session_user(
        self,
        token: str,
        now: str,
        idle_seconds: int | None = None,
        cap_seconds: int | None = None,
    ) -> str | None:
        pass
