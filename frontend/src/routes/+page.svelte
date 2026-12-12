<script lang="ts">
	import Camera from '@lucide/svelte/icons/camera';
	import Paperclip from '@lucide/svelte/icons/paperclip';
	import Send from '@lucide/svelte/icons/send';
	import X from '@lucide/svelte/icons/x';
	import Trash2 from '@lucide/svelte/icons/trash-2';
	import { onMount } from 'svelte';
	import { deleteConversation, getConversation, sendMessage, type OutgoingAttachment } from '$lib/api';
	import { renderMarkdown } from '$lib/markdown';
	import type { ChatMessage } from '$lib/types';
	import { Alert, AlertDescription } from '$lib/components/ui/alert/index.js';
	import { Badge } from '$lib/components/ui/badge/index.js';
	import { Button } from '$lib/components/ui/button/index.js';
	import { Card, CardContent, CardFooter } from '$lib/components/ui/card/index.js';
	import { ScrollArea } from '$lib/components/ui/scroll-area/index.js';
	import { Separator } from '$lib/components/ui/separator/index.js';

	const STORAGE_KEY = 'um-dia:conversation-id';

	function newId(): string {
		if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
		const bytes = new Uint8Array(16);
		crypto.getRandomValues(bytes);
		bytes[6] = (bytes[6] & 0x0f) | 0x40;
		bytes[8] = (bytes[8] & 0x3f) | 0x80;
		const hex = [...bytes].map((byte) => byte.toString(16).padStart(2, '0')).join('');
		return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
	}

	let conversationId = $state<string | null>(null);
	let messages = $state<ChatMessage[]>([]);
	let expiresIn = $state<number | null>(null);
	let draft = $state('');
	let sending = $state(false);
	let posting = $state(false);
	let loading = $state(true);
	let error = $state('');
	let listEl = $state<HTMLElement | null>(null);
	let fileEl = $state<HTMLInputElement | null>(null);
	let cameraEl = $state<HTMLInputElement | null>(null);
	let videoEl = $state<HTMLVideoElement | null>(null);
	let cameraStream = $state<MediaStream | null>(null);
	let cameraOpen = $state(false);
	let files = $state<PendingFile[]>([]);

	let canSend = $derived(
		(draft.trim().length > 0 || files.length > 0) && !sending && conversationId !== null
	);

	type PendingFile = {
		key: string;
		name: string;
		mediaType: string;
		dataBase64: string;
	};

	function isUuid(value: string): boolean {
		return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
			value
		);
	}

	function formatTime(iso: string): string {
		const date = new Date(iso);
		if (Number.isNaN(date.getTime())) return '';
		return new Intl.DateTimeFormat('pt-BR', {
			hour: '2-digit',
			minute: '2-digit'
		}).format(date);
	}

	function formatExpiry(seconds: number | null): string {
		if (seconds === null) return 'As 24 horas começam na primeira mensagem.';
		const total = Math.max(0, seconds);
		const hours = Math.floor(total / 3600);
		const minutes = Math.floor((total % 3600) / 60);
		if (hours === 0) return `Some em ${minutes} min se ninguém falar.`;
		return `Some em ${hours}h ${minutes.toString().padStart(2, '0')}min se ninguém falar.`;
	}

	function applyConversation(data: {
		conversation_id: string;
		messages: ChatMessage[];
		expires_in_seconds: number | null;
	}) {
		conversationId = data.conversation_id;
		messages = data.messages;
		expiresIn = data.expires_in_seconds;
		localStorage.setItem(STORAGE_KEY, data.conversation_id);
	}

	async function load(id: string) {
		loading = true;
		error = '';
		try {
			applyConversation(await getConversation(id));
		} catch (err) {
			error = err instanceof Error ? err.message : 'Não consegui carregar a conversa.';
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		const saved = localStorage.getItem(STORAGE_KEY);
		const id = saved && isUuid(saved) ? saved : newId();
		localStorage.setItem(STORAGE_KEY, id);
		conversationId = id;
		load(id);
	});

	$effect(() => {
		messages.length;
		posting;
		queueMicrotask(() => {
			if (listEl) listEl.scrollTop = listEl.scrollHeight;
		});
	});

	function readFile(file: File): Promise<PendingFile> {
		return new Promise((resolve, reject) => {
			const reader = new FileReader();
			reader.onload = () => {
				const result = String(reader.result ?? '');
				const match = result.match(/^data:([^;]+);base64,(.+)$/);
				if (!match) {
					reject(new Error('Não consegui ler o arquivo.'));
					return;
				}
				resolve({
					key: newId(),
					name: file.name,
					mediaType: match[1],
					dataBase64: match[2]
				});
			};
			reader.onerror = () => reject(new Error('Não consegui ler o arquivo.'));
			reader.readAsDataURL(file);
		});
	}

	async function onFiles(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const chosen = [...(input.files ?? [])];
		input.value = '';
		if (chosen.length === 0) return;
		error = '';
		const room = 4 - files.length;
		if (room <= 0) {
			error = 'Dá para anexar até 4 arquivos por mensagem.';
			return;
		}
		const next: PendingFile[] = [];
		for (const file of chosen.slice(0, room)) {
			if (file.size > 4 * 1024 * 1024) {
				error = 'Cada arquivo precisa ter até 4 MB.';
				continue;
			}
			try {
				next.push(await readFile(file));
			} catch (err) {
				error = err instanceof Error ? err.message : 'Não consegui ler o arquivo.';
			}
		}
		files = [...files, ...next].slice(0, 4);
	}

	function removeFile(key: string) {
		files = files.filter((file) => file.key !== key);
	}

	function closeCamera() {
		cameraStream?.getTracks().forEach((track) => track.stop());
		cameraStream = null;
		cameraOpen = false;
	}

	async function openCamera() {
		error = '';
		// No celular, http://IP não deixa usar a câmera direto. O input nativo abre ela.
		if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
			cameraEl?.click();
			return;
		}
		try {
			cameraStream = await navigator.mediaDevices.getUserMedia({
				video: { facingMode: 'environment' },
				audio: false
			});
		} catch {
			try {
				cameraStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
			} catch {
				cameraEl?.click();
				return;
			}
		}
		cameraOpen = true;
	}

	$effect(() => {
		if (videoEl && cameraStream) videoEl.srcObject = cameraStream;
	});

	function takePhoto() {
		if (!videoEl) return;
		const width = videoEl.videoWidth || 640;
		const height = videoEl.videoHeight || 480;
		const canvas = document.createElement('canvas');
		canvas.width = width;
		canvas.height = height;
		const context = canvas.getContext('2d');
		if (!context) return;
		context.drawImage(videoEl, 0, 0, width, height);
		const dataUrl = canvas.toDataURL('image/jpeg', 0.9);
		const match = dataUrl.match(/^data:([^;]+);base64,(.+)$/);
		if (!match) return;
		if (files.length >= 4) {
			error = 'Dá para anexar até 4 arquivos por mensagem.';
			closeCamera();
			return;
		}
		files = [
			...files,
			{
				key: newId(),
				name: `foto-${Date.now()}.jpg`,
				mediaType: match[1],
				dataBase64: match[2]
			}
		];
		closeCamera();
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		const text = draft.trim();
		const attached = files;
		if ((!text && attached.length === 0) || sending || !conversationId) return;

		sending = true;
		posting = true;
		error = '';
		const sent = text;
		const payload: OutgoingAttachment[] = attached.map((file) => ({
			name: file.name,
			media_type: file.mediaType,
			data_base64: file.dataBase64
		}));
		draft = '';
		files = [];
		messages = [
			...messages,
			{
				role: 'user',
				content: sent || 'Anexo: ' + attached.map((file) => file.name).join(', '),
				created_at: new Date().toISOString()
			}
		];

		try {
			const started = performance.now();
			const reply = await sendMessage(conversationId, sent, payload);
			const stillTyping = 900 - (performance.now() - started);
			if (stillTyping > 0) {
				await new Promise((resolve) => setTimeout(resolve, stillTyping));
			}
			applyConversation(reply);
		} catch (err) {
			messages = messages.slice(0, -1);
			draft = sent;
			files = attached;
			error = err instanceof Error ? err.message : 'Não consegui enviar.';
		} finally {
			sending = false;
			posting = false;
		}
	}

	function onKeydown(event: KeyboardEvent) {
		if (event.key === 'Enter' && !event.shiftKey) {
			event.preventDefault();
			const field = event.currentTarget as HTMLTextAreaElement;
			field.form?.requestSubmit();
		}
	}

	async function erase() {
		if (!conversationId || sending || messages.length === 0) return;
		if (!confirm('Apagar esta conversa agora?')) return;

		sending = true;
		error = '';
		try {
			await deleteConversation(conversationId);
			const id = newId();
			localStorage.setItem(STORAGE_KEY, id);
			conversationId = id;
			messages = [];
			expiresIn = null;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Não consegui apagar.';
		} finally {
			sending = false;
		}
	}
</script>

<main class="mx-auto flex min-h-dvh w-full max-w-3xl flex-col gap-4 px-4 py-6">
	<header class="flex flex-wrap items-start justify-between gap-4">
		<div class="flex items-center gap-3">
			<img src="/favicon.png?v=4" alt="" width="44" height="44" class="size-11 shrink-0" />
			<div>
				<p class="text-xs font-medium tracking-widest text-muted-foreground uppercase">memória de 1 dia</p>
				<h1 class="text-2xl font-semibold tracking-tight">JigIA</h1>
			</div>
		</div>
		<p class="text-sm leading-snug text-muted-foreground sm:text-right">
			Conversa agora.<br />Amanhã isso já era.
		</p>
	</header>

	<Card class="py-0">
		<CardContent class="p-0">
			<ScrollArea class="h-[min(58dvh,36rem)]" bind:viewportRef={listEl}>
				<div class="flex flex-col gap-3 px-4 py-4" aria-live="polite">
					{#if loading}
						<p class="py-16 text-center text-sm text-muted-foreground">Abrindo a conversa…</p>
					{:else if messages.length === 0}
						<p class="mx-auto max-w-md py-16 text-center text-sm text-muted-foreground">
							O Jig lembra deste dia. Manda uma mensagem — se quiser, diz como ele deve falar. Em 24 horas some.
						</p>
					{:else}
						{#each messages as message, index (message.created_at + index)}
							<article
								class="flex w-fit flex-col gap-1 {message.role === 'user'
									? 'max-w-[85%] self-end items-end'
									: 'max-w-[min(100%,42rem)] self-start items-start'}"
							>
								{#if message.role === 'assistant'}
									<span class="px-1 text-xs font-medium text-muted-foreground">Jig</span>
									<div class="chat-md overflow-x-auto rounded-2xl bg-muted px-3.5 py-2.5 text-sm leading-relaxed">
										{@html renderMarkdown(message.content)}
									</div>
								{:else}
									<p class="rounded-2xl bg-primary px-3 py-2 text-sm leading-relaxed whitespace-pre-wrap text-primary-foreground">
										{message.content}
									</p>
								{/if}
								<time class="px-1 text-[11px] text-muted-foreground" datetime={message.created_at}>
									{formatTime(message.created_at)}
								</time>
							</article>
						{/each}
					{/if}
					{#if posting}
						<article class="flex w-fit flex-col gap-1 self-start" aria-live="polite">
							<span class="px-1 text-xs font-medium text-muted-foreground">Jig</span>
							<div
								class="flex h-9 items-center gap-1 rounded-2xl bg-muted px-3.5"
								role="status"
								aria-label="Jig está digitando"
							>
								<span class="typing-dot size-1.5 rounded-full bg-foreground/70"></span>
								<span class="typing-dot size-1.5 rounded-full bg-foreground/70"></span>
								<span class="typing-dot size-1.5 rounded-full bg-foreground/70"></span>
							</div>
						</article>
					{/if}
				</div>
			</ScrollArea>
		</CardContent>

		<Separator />

		{#if error}
			<div class="px-4 pt-3">
				<Alert variant="destructive">
					<AlertDescription>{error}</AlertDescription>
				</Alert>
			</div>
		{/if}

		<form class="flex flex-col gap-2 px-4 py-3" onsubmit={submit}>
			{#if files.length > 0}
				<ul class="flex flex-wrap gap-2">
					{#each files as file (file.key)}
						<li class="flex items-center gap-1 rounded-full bg-muted px-2 py-1 text-xs">
							<span class="max-w-40 truncate">{file.name}</span>
							<button
								type="button"
								class="text-muted-foreground"
								aria-label="Tirar {file.name}"
								onclick={() => removeFile(file.key)}
							>
								<X class="size-3" />
							</button>
						</li>
					{/each}
				</ul>
			{/if}
			<div class="flex items-center gap-2">
				<input
					bind:this={fileEl}
					class="sr-only"
					type="file"
					accept="application/pdf,image/jpeg,image/png,image/webp,image/gif"
					multiple
					onchange={onFiles}
				/>
				<input
					bind:this={cameraEl}
					class="sr-only"
					type="file"
					accept="image/*"
					capture="environment"
					onchange={onFiles}
				/>
				<div class="flex h-10 min-w-0 flex-1 items-center rounded-lg border border-input bg-transparent pr-1 pl-0.5">
					<button
						type="button"
						class="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
						aria-label="Anexar PDF ou foto"
						disabled={sending}
						onclick={() => fileEl?.click()}
					>
						<Paperclip class="size-4" />
					</button>
					<button
						type="button"
						class="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
						aria-label="Abrir a câmera"
						disabled={sending}
						onclick={openCamera}
					>
						<Camera class="size-4" />
					</button>
					<label class="sr-only" for="mensagem">Mensagem</label>
					<textarea
						id="mensagem"
						bind:value={draft}
						rows="1"
						maxlength="4000"
						placeholder="Mensagem"
						enterkeyhint="send"
						class="h-8 min-w-0 flex-1 resize-none bg-transparent px-1 py-1.5 text-sm outline-none placeholder:text-muted-foreground"
						onkeydown={onKeydown}
					></textarea>
				</div>
				<Button type="submit" size="icon" class="size-10 shrink-0" aria-label="Enviar" disabled={!canSend}>
					<Send />
				</Button>
			</div>
		</form>

		<CardFooter class="flex-col items-start gap-2 sm:flex-row sm:items-center sm:justify-between">
			<Badge variant="secondary">{loading ? 'Abrindo…' : formatExpiry(expiresIn)}</Badge>
			<Button
				variant="ghost"
				type="button"
				onclick={erase}
				disabled={sending || messages.length === 0}
			>
				<Trash2 />
				Apagar agora
			</Button>
		</CardFooter>
	</Card>

	{#if cameraOpen}
		<div class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
			<div class="w-full max-w-md rounded-xl bg-background p-4 shadow-lg">
				<video bind:this={videoEl} class="aspect-video w-full rounded-lg bg-black object-cover" autoplay playsinline muted></video>
				<div class="mt-3 flex justify-end gap-2">
					<Button type="button" variant="ghost" onclick={closeCamera}>Cancelar</Button>
					<Button type="button" onclick={takePhoto}>Tirar foto</Button>
				</div>
			</div>
		</div>
	{/if}

	<details class="text-sm text-muted-foreground">
		<summary class="cursor-pointer">sobre esta conversa</summary>
		<p class="mt-2">Sem login. O id fica só neste navegador e é o que amarra o histórico.</p>
		{#if conversationId}
			<code class="mt-1 block break-all font-mono text-xs">{conversationId}</code>
		{/if}
	</details>
</main>
