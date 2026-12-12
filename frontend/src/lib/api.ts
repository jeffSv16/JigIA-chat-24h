import type { ChatResponse, Conversation } from './types';

async function readError(response: Response): Promise<string> {
	try {
		const body = await response.json();
		if (typeof body.detail === 'string') return body.detail;
	} catch {
		// a API às vezes responde sem JSON
	}
	return `A API respondeu com erro ${response.status}.`;
}

export async function getConversation(id: string): Promise<Conversation> {
	const response = await fetch(`/api/chat/${id}`);
	if (!response.ok) throw new Error(await readError(response));
	return response.json();
}

export interface OutgoingAttachment {
	name: string;
	media_type: string;
	data_base64: string;
}

export async function sendMessage(
	id: string,
	message: string,
	attachments: OutgoingAttachment[] = []
): Promise<ChatResponse> {
	const response = await fetch('/api/chat', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ conversation_id: id, message, attachments })
	});
	if (!response.ok) throw new Error(await readError(response));
	return response.json();
}

export async function deleteConversation(id: string): Promise<void> {
	const response = await fetch(`/api/chat/${id}`, { method: 'DELETE' });
	if (!response.ok && response.status !== 204) throw new Error(await readError(response));
}
