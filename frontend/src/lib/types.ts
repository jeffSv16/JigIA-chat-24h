export type Role = 'user' | 'assistant';

export interface ChatMessage {
	role: Role;
	content: string;
	created_at: string;
}

export interface Conversation {
	conversation_id: string;
	messages: ChatMessage[];
	expires_in_seconds: number | null;
}

export interface ChatResponse extends Conversation {
	reply: string;
}
