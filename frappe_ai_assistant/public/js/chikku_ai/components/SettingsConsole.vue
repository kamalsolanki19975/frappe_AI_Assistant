<template>
	<div class="cai-settings">
		<div class="cai-tabs" role="tablist">
			<button
				v-for="t in visibleTabs"
				:key="t.id"
				type="button"
				role="tab"
				:aria-selected="activeTab === t.id"
				class="cai-tab"
				:class="{ active: activeTab === t.id }"
				@click="activeTab = t.id"
			>
				{{ t.label }}
			</button>
		</div>

		<div v-if="notice" class="cai-banner" :class="notice.type === 'err' ? 'cai-banner--err' : 'cai-banner--ok'">
			<span>{{ notice.text }}</span>
			<button type="button" class="cai-icon-btn cai-small" @click="notice = null">✕</button>
		</div>

		<div v-if="loading" class="cai-center"><span class="cai-spinner"></span></div>

		<!-- TAB 1: CREDITS & LEDGER (Visible to all permitted users + Admin adjust) -->
		<div v-else-if="activeTab === 'credits'" class="cai-tab-body">
			<div class="cai-cards-grid">
				<div class="cai-stat-card">
					<div class="cai-muted cai-small">Available Credits ({{ billing.wallet?.wallet_key || "BUSINESS" }})</div>
					<div class="cai-stat-val">{{ billing.wallet?.balance ?? 0 }}</div>
					<div class="cai-small" :class="billing.wallet?.low_balance ? 'cai-err' : 'cai-ok'">
						{{ billing.wallet?.low_balance ? "Low balance — top-up recommended" : "Active & Healthy" }}
					</div>
				</div>
				<div class="cai-stat-card">
					<div class="cai-muted cai-small">Total Purchased / Granted</div>
					<div class="cai-stat-val">{{ billing.wallet?.total_purchased ?? 0 }}</div>
					<div class="cai-small cai-muted">{{ billing.wallet?.wallet_type || "Business Wallet" }}</div>
				</div>
				<div class="cai-stat-card">
					<div class="cai-muted cai-small">Total Consumed</div>
					<div class="cai-stat-val">{{ billing.wallet?.total_used ?? 0 }}</div>
					<div class="cai-small cai-muted">Rate: {{ settings.credits_per_1k_tokens ?? 1 }} Cr / 1k tok</div>
				</div>
			</div>

			<div class="cai-section">
				<div class="cai-section__hdr">
					<strong>Buy Business Credits (Razorpay)</strong>
					<span class="cai-pill" :class="billing.razorpay?.ready ? 'cai-pill--ok' : 'cai-pill--warn'">
						{{ billing.razorpay?.ready ? `Razorpay ${billing.razorpay.mode}` : "Razorpay Setup Required" }}
					</span>
				</div>
				<div class="cai-pack-grid">
					<div v-for="p in billing.packages || []" :key="p.name" class="cai-pack-card">
						<div class="cai-pack-top">
							<strong>{{ p.package_name }}</strong>
							<span v-if="p.badge" class="cai-pill cai-pill--ok">{{ p.badge }}</span>
						</div>
						<div class="cai-pack-credits">{{ p.credits }} Credits</div>
						<div class="cai-pack-price">{{ p.currency }} {{ p.amount }}</div>
						<p v-if="p.description" class="cai-small cai-muted">{{ p.description }}</p>
						<button
							type="button"
							class="cai-btn cai-btn--primary"
							:disabled="busy || !billing.razorpay?.ready"
							@click="payWithRazorpay(p)"
						>
							{{ billing.razorpay?.ready ? "Top Up with Razorpay" : "Configure Razorpay First" }}
						</button>
					</div>
				</div>
			</div>

			<div v-if="isAdmin" class="cai-section">
				<div class="cai-section__hdr"><strong>Admin Credit Rules &amp; Manual Grant</strong></div>
				<div class="cai-form-grid">
					<label class="cai-chk">
						<input type="checkbox" v-model="settings.credits_enabled" :true-value="1" :false-value="0" />
						<span>Enable Business Credit Gating</span>
					</label>
					<label class="cai-field">
						<span>Credit Scope</span>
						<select v-model="settings.credit_scope">
							<option value="Business Wallet">Business Wallet (Shared)</option>
							<option value="Per User">Per User</option>
						</select>
					</label>
					<label class="cai-field">
						<span>Credits per 1,000 Tokens</span>
						<input type="number" step="0.1" v-model.number="settings.credits_per_1k_tokens" />
					</label>
					<label class="cai-field">
						<span>Minimum Credits / Turn</span>
						<input type="number" step="0.5" v-model.number="settings.min_credits_per_turn" />
					</label>
					<label class="cai-field">
						<span>Low Balance Alert Threshold</span>
						<input type="number" v-model.number="settings.low_credit_threshold" />
					</label>
				</div>
				<div class="cai-actions-row">
					<button type="button" class="cai-btn cai-btn--primary" :disabled="busy" @click="saveAllSettings">
						Save Credit Rules
					</button>
				</div>

				<div class="cai-divider"></div>
				<div class="cai-form-grid">
					<label class="cai-field">
						<span>Adjust Credits (+ Grant / - Deduct)</span>
						<input type="number" step="10" v-model.number="creditAdjust.delta" placeholder="e.g. 500" />
					</label>
					<label class="cai-field">
						<span>Reason / Reference Note</span>
						<input type="text" v-model="creditAdjust.notes" placeholder="e.g. Monthly corporate allocation" />
					</label>
				</div>
				<div class="cai-actions-row">
					<button type="button" class="cai-btn" :disabled="busy || !creditAdjust.delta" @click="submitCreditAdjust">
						Apply Credit Adjustment
					</button>
				</div>
			</div>

			<div class="cai-section">
				<div class="cai-section__hdr"><strong>Recent Credit Ledger</strong></div>
				<div class="cai-table-wrap">
					<table class="cai-table">
						<thead>
							<tr>
								<th>Type</th>
								<th>Delta</th>
								<th>Balance</th>
								<th>User / Model</th>
								<th>Note</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="l in billing.ledger || []" :key="l.name">
								<td>{{ l.entry_type }}</td>
								<td :class="l.credits_delta >= 0 ? 'cai-ok' : 'cai-err'">
									{{ l.credits_delta >= 0 ? `+${l.credits_delta}` : l.credits_delta }}
								</td>
								<td><strong>{{ l.balance_after }}</strong></td>
								<td class="cai-small">{{ l.user }} {{ l.model ? `· ${l.model}` : "" }}</td>
								<td class="cai-small cai-muted">{{ l.notes }}</td>
							</tr>
							<tr v-if="!(billing.ledger || []).length">
								<td colspan="5" class="cai-muted">No credit movements yet.</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</div>

		<!-- TAB 2: AI PROVIDERS & NVIDIA KEY -->
		<div v-else-if="activeTab === 'providers' && isAdmin" class="cai-tab-body">
			<div class="cai-section">
				<div class="cai-section__hdr">
					<strong>Configured LLM Providers</strong>
					<button type="button" class="cai-btn" @click="presetNvidia">+ Preset NVIDIA Nemotron</button>
				</div>
				<div class="cai-list">
					<div v-for="p in providers" :key="p.name" class="cai-row-card">
						<div>
							<div class="cai-row-title">
								<strong>{{ p.provider_name }}</strong>
								<span class="cai-pill">{{ p.provider_type }}</span>
								<span v-if="settings.reasoning_provider === p.name" class="cai-pill cai-pill--ok">Active Main</span>
								<span v-if="p.has_api_key" class="cai-pill cai-pill--ok">Key Saved</span>
								<span v-else class="cai-pill cai-pill--warn">No Key</span>
							</div>
							<div class="cai-small cai-muted">
								Model: <code>{{ p.default_model }}</code> · URL: {{ p.base_url || "Default" }}
								<span v-if="p.last_test_status"> · Test: <strong>{{ p.last_test_status }}</strong></span>
							</div>
						</div>
						<div class="cai-row-btns">
							<button type="button" class="cai-btn" @click="editProvider(p)">Edit</button>
							<button type="button" class="cai-btn" :disabled="busy" @click="runTestProvider(p.name)">Test</button>
							<button type="button" class="cai-btn cai-btn--danger" :disabled="busy" @click="removeProvider(p.name)">Delete</button>
						</div>
					</div>
				</div>
			</div>

			<div class="cai-section">
				<div class="cai-section__hdr">
					<strong>Add / Update Provider &amp; API Key</strong>
				</div>
				<div class="cai-form-grid">
					<label class="cai-field">
						<span>Provider Name *</span>
						<input type="text" v-model="pForm.provider_name" placeholder="e.g. nvidia" />
					</label>
					<label class="cai-field">
						<span>Provider Type *</span>
						<select v-model="pForm.provider_type" @change="onProviderTypeChange">
							<option value="NVIDIA">NVIDIA (integrate.api.nvidia.com)</option>
							<option value="OpenAI">OpenAI</option>
							<option value="Anthropic">Anthropic</option>
							<option value="Google Gemini">Google Gemini</option>
							<option value="OpenAI-Compatible">OpenAI-Compatible</option>
							<option value="Sarvam">Sarvam (Speech)</option>
						</select>
					</label>
					<label class="cai-field">
						<span>Base URL</span>
						<input type="text" v-model="pForm.base_url" placeholder="https://integrate.api.nvidia.com/v1" />
					</label>
					<label class="cai-field">
						<span>Default Model ID *</span>
						<input type="text" v-model="pForm.default_model" placeholder="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning" />
					</label>
					<label class="cai-field">
						<span>API Key (leave blank to keep existing)</span>
						<input type="password" v-model="pForm.api_key" placeholder="nvapi-..." autocomplete="off" />
					</label>
					<label class="cai-field">
						<span>Top P (0 - 1)</span>
						<input type="number" step="0.01" min="0" max="1" v-model.number="pForm.top_p" />
					</label>
					<label class="cai-field">
						<span>Reasoning Budget (tokens)</span>
						<input type="number" step="1024" min="0" v-model.number="pForm.reasoning_budget" />
					</label>
					<label class="cai-field">
						<span>Max Output Tokens</span>
						<input type="number" step="1024" min="256" v-model.number="pForm.default_max_tokens" />
					</label>
					<label class="cai-field">
						<span>Timeout (Seconds)</span>
						<input type="number" min="5" max="600" v-model.number="pForm.timeout_seconds" />
					</label>
				</div>
				<div class="cai-checks-row">
					<label class="cai-chk"><input type="checkbox" v-model="pForm.enabled" :true-value="1" :false-value="0" /><span>Enabled</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="pForm.supports_streaming" :true-value="1" :false-value="0" /><span>Streaming</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="pForm.supports_tools" :true-value="1" :false-value="0" /><span>Tool Calling</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="pForm.supports_vision" :true-value="1" :false-value="0" /><span>Vision / Image URL</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="pForm.set_as_main" :true-value="1" :false-value="0" /><span>Set as Active Main Model</span></label>
				</div>
				<div class="cai-actions-row">
					<button type="button" class="cai-btn cai-btn--primary" :disabled="busy" @click="submitProvider">
						Save Provider &amp; Key
					</button>
					<button v-if="pForm.provider_name" type="button" class="cai-btn" :disabled="busy" @click="runTestProvider(pForm.provider_name)">
						Test Saved Provider
					</button>
				</div>
			</div>
		</div>

		<!-- TAB 3: ROLES & USER PERMISSIONS -->
		<div v-else-if="activeTab === 'roles' && isAdmin" class="cai-tab-body">
			<div class="cai-section">
				<div class="cai-section__hdr"><strong>Create Role &amp; Grant AI Portal Access</strong></div>
				<div class="cai-form-grid">
					<label class="cai-field">
						<span>New Role Name</span>
						<input type="text" v-model="newRoleName" placeholder="e.g. AI Finance User" />
					</label>
					<label class="cai-field">
						<span>Allowed Extra Access Roles (comma-separated)</span>
						<input type="text" v-model="settings.allowed_access_roles" placeholder="Chikku AI Sales User, ..." />
					</label>
				</div>
				<div class="cai-actions-row">
					<button type="button" class="cai-btn cai-btn--primary" :disabled="busy || !newRoleName.trim()" @click="submitNewRole">
						Create Role &amp; Allow AI Access
					</button>
					<button type="button" class="cai-btn" :disabled="busy" @click="saveAllSettings">
						Save Allowed Roles List
					</button>
				</div>
			</div>

			<div class="cai-section">
				<div class="cai-section__hdr">
					<strong>Assign AI Permissions to Users</strong>
					<input type="text" v-model="userFilter" class="cai-search-inline" placeholder="Filter users..." />
				</div>
				<div class="cai-table-wrap">
					<table class="cai-table">
						<thead>
							<tr>
								<th>User</th>
								<th v-for="r in aiRoles" :key="r">{{ r }}</th>
								<th>Save</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="u in filteredUsers" :key="u.name">
								<td>
									<strong>{{ u.full_name || u.name }}</strong>
									<div class="cai-small cai-muted">{{ u.email || u.name }}</div>
								</td>
								<td v-for="r in aiRoles" :key="r">
									<input
										type="checkbox"
										:checked="(u.roles || []).includes(r)"
										@change="toggleUserRole(u, r, $event.target.checked)"
									/>
								</td>
								<td>
									<button type="button" class="cai-btn" :disabled="busy" @click="saveUserRoles(u)">Save</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</div>

		<!-- TAB 4: RAZORPAY DESIGN & GATEWAY CONFIG -->
		<div v-else-if="activeTab === 'razorpay' && isAdmin" class="cai-tab-body">
			<div class="cai-design-box">
				<strong>Razorpay Integration Architecture</strong>
				<ol class="cai-flow-steps">
					<li><strong>1. Order Creation:</strong> Frontend requests a credit package → Backend validates price &amp; calls <code>POST /v1/orders</code> with Key ID &amp; encrypted Key Secret → logs <code>Chikku AI Payment Transaction</code> (<code>Created</code>).</li>
					<li><strong>2. Checkout UI:</strong> Browser loads <code>checkout.razorpay.com/v1/checkout.js</code> with server <code>order_id</code> (secrets never leave the server).</li>
					<li><strong>3. HMAC-SHA256 Verification:</strong> Server verifies <code>razorpay_order_id|razorpay_payment_id</code> against <code>razorpay_signature</code> and atomically credits the Business Wallet with idempotency lock.</li>
					<li><strong>4. Webhook Fallback:</strong> <code>POST {{ webhookUrl }}</code> verifies <code>X-Razorpay-Signature</code> for asynchronous capture confirmation.</li>
				</ol>
			</div>

			<div class="cai-section">
				<div class="cai-section__hdr"><strong>Razorpay Gateway Credentials</strong></div>
				<div class="cai-form-grid">
					<label class="cai-chk">
						<input type="checkbox" v-model="settings.razorpay_enabled" :true-value="1" :false-value="0" />
						<span>Enable Razorpay Payments</span>
					</label>
					<label class="cai-field">
						<span>Mode</span>
						<select v-model="settings.razorpay_mode">
							<option value="Test">Test Sandbox</option>
							<option value="Live">Live Production</option>
						</select>
					</label>
					<label class="cai-field">
						<span>Currency</span>
						<input type="text" v-model="settings.razorpay_currency" placeholder="INR" />
					</label>
					<label class="cai-field">
						<span>Razorpay Key ID (Public)</span>
						<input type="text" v-model="settings.razorpay_key_id" placeholder="rzp_test_..." />
					</label>
					<label class="cai-field">
						<span>Razorpay Key Secret {{ settings.has_razorpay_key_secret ? "(Saved ✓)" : "" }}</span>
						<input type="password" v-model="razorpaySecretInput" placeholder="Leave blank to keep existing" autocomplete="off" />
					</label>
					<label class="cai-field">
						<span>Webhook Secret {{ settings.has_razorpay_webhook_secret ? "(Saved ✓)" : "" }}</span>
						<input type="password" v-model="razorpayWebhookInput" placeholder="Leave blank to keep existing" autocomplete="off" />
					</label>
				</div>
				<div class="cai-actions-row">
					<button type="button" class="cai-btn cai-btn--primary" :disabled="busy" @click="saveRazorpayConfig">
						Save Razorpay Settings
					</button>
					<button type="button" class="cai-btn" :disabled="busy" @click="testRazorpayConn">
						Test Razorpay Connection
					</button>
				</div>
			</div>

			<div class="cai-section">
				<div class="cai-section__hdr"><strong>Credit Packages</strong></div>
				<div class="cai-form-grid">
					<label class="cai-field"><span>Package Name</span><input type="text" v-model="pkgForm.package_name" placeholder="Pro Pack (5,000 Credits)" /></label>
					<label class="cai-field"><span>Credits</span><input type="number" v-model.number="pkgForm.credits" /></label>
					<label class="cai-field"><span>Amount (INR)</span><input type="number" v-model.number="pkgForm.amount" /></label>
					<label class="cai-field"><span>Badge</span><input type="text" v-model="pkgForm.badge" placeholder="Popular" /></label>
				</div>
				<div class="cai-actions-row">
					<button type="button" class="cai-btn" :disabled="busy || !pkgForm.package_name" @click="submitPackage">
						Save Credit Package
					</button>
				</div>
				<div class="cai-table-wrap" style="margin-top: 8px">
					<table class="cai-table">
						<thead><tr><th>Package</th><th>Credits</th><th>Price</th><th>Status</th></tr></thead>
						<tbody>
							<tr v-for="p in packagesAll" :key="p.name">
								<td><strong>{{ p.package_name }}</strong></td>
								<td>{{ p.credits }}</td>
								<td>{{ p.currency }} {{ p.amount }}</td>
								<td>{{ p.enabled ? "Active" : "Disabled" }}</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</div>

		<!-- TAB 5: ALL ASSISTANT & MODEL OPTIONS -->
		<div v-else-if="activeTab === 'options' && isAdmin" class="cai-tab-body">
			<div class="cai-section">
				<div class="cai-section__hdr"><strong>General, Slots &amp; Limits</strong></div>
				<div class="cai-form-grid">
					<label class="cai-field"><span>Assistant Name</span><input type="text" v-model="settings.assistant_name" /></label>
					<label class="cai-field">
						<span>Main Reasoning Provider</span>
						<select v-model="settings.reasoning_provider">
							<option value="">-- Select --</option>
							<option v-for="p in providers" :key="p.name" :value="p.name">{{ p.provider_name }} ({{ p.default_model }})</option>
						</select>
					</label>
					<label class="cai-field"><span>Main Model Override</span><input type="text" v-model="settings.reasoning_model" /></label>
					<label class="cai-field">
						<span>Fallback Provider</span>
						<select v-model="settings.fallback_provider">
							<option value="">-- None --</option>
							<option v-for="p in providers" :key="p.name" :value="p.name">{{ p.provider_name }}</option>
						</select>
					</label>
					<label class="cai-field"><span>Temperature</span><input type="number" step="0.05" min="0" max="2" v-model.number="settings.temperature" /></label>
					<label class="cai-field"><span>Max Response Tokens</span><input type="number" step="256" v-model.number="settings.max_response_tokens" /></label>
					<label class="cai-field"><span>Requests / Min / User</span><input type="number" v-model.number="settings.user_requests_per_minute" /></label>
					<label class="cai-field"><span>Requests / Day / User</span><input type="number" v-model.number="settings.user_requests_per_day" /></label>
					<label class="cai-field"><span>Daily Token Limit / User</span><input type="number" v-model.number="settings.user_daily_token_limit" /></label>
				</div>
				<div class="cai-checks-row">
					<label class="cai-chk"><input type="checkbox" v-model="settings.enabled" :true-value="1" :false-value="0" /><span>Assistant Enabled</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.chat_enabled" :true-value="1" :false-value="0" /><span>Chat</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.streaming_enabled" :true-value="1" :false-value="0" /><span>Streaming</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.erp_context_enabled" :true-value="1" :false-value="0" /><span>ERP Context</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.erp_read_tools_enabled" :true-value="1" :false-value="0" /><span>ERP Read Tools</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.draft_actions_enabled" :true-value="1" :false-value="0" /><span>Draft Actions</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.attachments_enabled" :true-value="1" :false-value="0" /><span>Attachments</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.image_processing_enabled" :true-value="1" :false-value="0" /><span>Vision / Images</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.excel_enabled" :true-value="1" :false-value="0" /><span>Excel</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.import_enabled" :true-value="1" :false-value="0" /><span>Import Studio</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.analytics_enabled" :true-value="1" :false-value="0" /><span>Analytics</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.document_intelligence_enabled" :true-value="1" :false-value="0" /><span>Documents</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.knowledge_enabled" :true-value="1" :false-value="0" /><span>Knowledge Base</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.voice_enabled" :true-value="1" :false-value="0" /><span>Voice</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.hindi_enabled" :true-value="1" :false-value="0" /><span>Hindi</span></label>
					<label class="cai-chk"><input type="checkbox" v-model="settings.hinglish_enabled" :true-value="1" :false-value="0" /><span>Hinglish</span></label>
				</div>
				<div class="cai-actions-row">
					<button type="button" class="cai-btn cai-btn--primary" :disabled="busy" @click="saveAllSettings">
						Save All Assistant Options
					</button>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";

const props = defineProps({
	api: Object,
	store: Object,
	isAdmin: Boolean,
	initialTab: { type: String, default: "credits" },
});

const activeTab = ref(props.initialTab || (props.isAdmin ? "providers" : "credits"));
const loading = ref(true);
const busy = ref(false);
const notice = ref(null);
const billing = ref({ wallet: {}, packages: [], ledger: [], transactions: [], razorpay: {} });
const providers = ref([]);
const settings = reactive({});
const aiRoles = ref([]);
const users = ref([]);
const packagesAll = ref([]);
const webhookUrl = ref("");
const userFilter = ref("");
const newRoleName = ref("");
const razorpaySecretInput = ref("");
const razorpayWebhookInput = ref("");
const creditAdjust = reactive({ delta: 500, notes: "" });
const pkgForm = reactive({ package_name: "", credits: 5000, amount: 3499, currency: "INR", badge: "", enabled: 1 });

const pForm = reactive({
	provider_name: "nvidia",
	provider_type: "NVIDIA",
	base_url: "https://integrate.api.nvidia.com/v1",
	default_model: "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
	api_key: "",
	top_p: 0.95,
	reasoning_budget: 16384,
	default_max_tokens: 65536,
	timeout_seconds: 60,
	enabled: 1,
	supports_streaming: 1,
	supports_tools: 1,
	supports_vision: 1,
	set_as_main: 1,
});

const visibleTabs = computed(() => {
	const tabs = [{ id: "credits", label: "Credits & Wallet" }];
	if (props.isAdmin) {
		tabs.push(
			{ id: "providers", label: "Providers & Keys" },
			{ id: "roles", label: "Roles & Permissions" },
			{ id: "razorpay", label: "Razorpay Integration" },
			{ id: "options", label: "All Options" },
		);
	}
	return tabs;
});

const filteredUsers = computed(() => {
	const q = userFilter.value.trim().toLowerCase();
	if (!q) return users.value.slice(0, 40);
	return users.value.filter(
		(u) => (u.full_name || "").toLowerCase().includes(q) || (u.name || "").toLowerCase().includes(q)
	).slice(0, 40);
});

function showNotice(type, text) {
	notice.value = { type, text };
}

async function loadData() {
	loading.value = true;
	try {
		if (props.isAdmin) {
			const res = await props.api.getAdminConsole();
			providers.value = res.providers || [];
			Object.assign(settings, res.settings || {});
			aiRoles.value = res.ai_roles || [];
			users.value = res.users || [];
			billing.value = res.billing || billing.value;
			packagesAll.value = res.billing?.packages_all || [];
			webhookUrl.value = res.webhook_url || "";
		} else {
			billing.value = await props.api.getBillingOverview();
		}
		if (billing.value.wallet) {
			props.store.state.credits = { ...props.store.state.credits, ...billing.value.wallet };
		}
	} catch (e) {
		showNotice("err", e.message || "Failed to load settings.");
	} finally {
		loading.value = false;
	}
}

watch(() => props.initialTab, (val) => {
	if (val) activeTab.value = val;
});

onMounted(loadData);

function onProviderTypeChange() {
	if (pForm.provider_type === "NVIDIA") {
		pForm.base_url = "https://integrate.api.nvidia.com/v1";
		if (!pForm.default_model) pForm.default_model = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning";
		pForm.top_p = 0.95;
		pForm.reasoning_budget = 16384;
		pForm.default_max_tokens = 65536;
		pForm.supports_vision = 1;
	} else if (pForm.provider_type === "OpenAI") {
		pForm.base_url = "https://api.openai.com/v1";
	} else if (pForm.provider_type === "Google Gemini") {
		pForm.base_url = "https://generativelanguage.googleapis.com/v1beta/openai";
	}
}

function presetNvidia() {
	Object.assign(pForm, {
		provider_name: "nvidia",
		provider_type: "NVIDIA",
		base_url: "https://integrate.api.nvidia.com/v1",
		default_model: "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
		api_key: "",
		top_p: 0.95,
		reasoning_budget: 16384,
		default_max_tokens: 65536,
		timeout_seconds: 60,
		enabled: 1,
		supports_streaming: 1,
		supports_tools: 1,
		supports_vision: 1,
		set_as_main: 1,
	});
}

function editProvider(p) {
	Object.assign(pForm, {
		provider_name: p.provider_name || p.name,
		provider_type: p.provider_type,
		base_url: p.base_url || "",
		default_model: p.default_model || "",
		api_key: "",
		top_p: p.top_p ?? 0.95,
		reasoning_budget: p.reasoning_budget ?? 16384,
		default_max_tokens: p.default_max_tokens ?? 65536,
		timeout_seconds: p.timeout_seconds ?? 60,
		enabled: p.enabled ? 1 : 0,
		supports_streaming: p.supports_streaming ? 1 : 0,
		supports_tools: p.supports_tools ? 1 : 0,
		supports_vision: p.supports_vision ? 1 : 0,
		set_as_main: settings.reasoning_provider === p.name ? 1 : 0,
	});
}

async function submitProvider() {
	busy.value = true;
	try {
		await props.api.saveProvider({ ...pForm });
		pForm.api_key = "";
		showNotice("ok", `Provider '${pForm.provider_name}' saved.`);
		await loadData();
		props.store.state.status = settings.reasoning_provider ? "ready" : props.store.state.status;
	} catch (e) {
		showNotice("err", e.message || "Could not save provider.");
	} finally {
		busy.value = false;
	}
}

async function runTestProvider(name) {
	busy.value = true;
	try {
		const res = await props.api.testProvider(name);
		if (res.ok) showNotice("ok", `Provider '${name}' OK (${res.model}, ${res.latency_ms} ms).`);
		else showNotice("err", `Provider '${name}' failed: ${res.status}`);
		await loadData();
	} catch (e) {
		showNotice("err", e.message || "Provider test failed.");
	} finally {
		busy.value = false;
	}
}

async function removeProvider(name) {
	busy.value = true;
	try {
		await props.api.deleteProvider(name);
		showNotice("ok", `Deleted provider '${name}'.`);
		await loadData();
	} catch (e) {
		showNotice("err", e.message || "Delete failed.");
	} finally {
		busy.value = false;
	}
}

async function saveAllSettings() {
	busy.value = true;
	try {
		await props.api.saveSettings({ ...settings });
		showNotice("ok", "Settings saved.");
		await loadData();
	} catch (e) {
		showNotice("err", e.message || "Failed to save settings.");
	} finally {
		busy.value = false;
	}
}

async function saveRazorpayConfig() {
	busy.value = true;
	try {
		const payload = { ...settings };
		if (razorpaySecretInput.value.trim()) payload.razorpay_key_secret = razorpaySecretInput.value.trim();
		if (razorpayWebhookInput.value.trim()) payload.razorpay_webhook_secret = razorpayWebhookInput.value.trim();
		await props.api.saveSettings(payload);
		razorpaySecretInput.value = "";
		razorpayWebhookInput.value = "";
		showNotice("ok", "Razorpay settings saved.");
		await loadData();
	} catch (e) {
		showNotice("err", e.message || "Failed to save Razorpay settings.");
	} finally {
		busy.value = false;
	}
}

async function testRazorpayConn() {
	busy.value = true;
	try {
		const res = await props.api.testRazorpay();
		showNotice(res.ok ? "ok" : "err", res.message || (res.ok ? "Connected" : "Failed"));
	} catch (e) {
		showNotice("err", e.message || "Razorpay test failed.");
	} finally {
		busy.value = false;
	}
}

async function submitNewRole() {
	busy.value = true;
	try {
		await props.api.createRole(newRoleName.value.trim(), 1);
		showNotice("ok", `Role '${newRoleName.value.trim()}' ready with Chikku AI access.`);
		newRoleName.value = "";
		await loadData();
	} catch (e) {
		showNotice("err", e.message || "Role creation failed.");
	} finally {
		busy.value = false;
	}
}

function toggleUserRole(u, role, checked) {
	const cur = new Set(u.roles || []);
	if (checked) cur.add(role);
	else cur.delete(role);
	u.roles = Array.from(cur);
}

async function saveUserRoles(u) {
	busy.value = true;
	try {
		await props.api.updateUserRoles(u.name, u.roles || []);
		showNotice("ok", `Updated AI roles for ${u.full_name || u.name}.`);
	} catch (e) {
		showNotice("err", e.message || "Failed to update user roles.");
	} finally {
		busy.value = false;
	}
}

async function submitCreditAdjust() {
	busy.value = true;
	try {
		const res = await props.api.adjustCredits(billing.value.wallet?.wallet_key || "BUSINESS", creditAdjust.delta, creditAdjust.notes);
		creditAdjust.notes = "";
		showNotice("ok", `Wallet updated. New balance: ${res.balance_after} credits.`);
		await loadData();
	} catch (e) {
		showNotice("err", e.message || "Credit adjustment failed.");
	} finally {
		busy.value = false;
	}
}

async function submitPackage() {
	busy.value = true;
	try {
		await props.api.saveCreditPackage({ ...pkgForm });
		showNotice("ok", `Credit package '${pkgForm.package_name}' saved.`);
		pkgForm.package_name = "";
		await loadData();
	} catch (e) {
		showNotice("err", e.message || "Failed to save package.");
	} finally {
		busy.value = false;
	}
}

function loadRazorpayCheckoutScript() {
	if (window.Razorpay) return Promise.resolve();
	return new Promise((resolve, reject) => {
		const s = document.createElement("script");
		s.src = "https://checkout.razorpay.com/v1/checkout.js";
		s.onload = () => resolve();
		s.onerror = () => reject(new Error("Could not load Razorpay Checkout script."));
		document.head.appendChild(s);
	});
}

async function payWithRazorpay(pkg) {
	busy.value = true;
	try {
		const order = await props.api.createRazorpayOrder(pkg.name);
		await loadRazorpayCheckoutScript();
		const rzp = new window.Razorpay({
			key: order.key_id,
			amount: order.amount_paise,
			currency: order.currency,
			name: settings.assistant_name || "Chikku AI",
			description: `${order.package_name} (${order.credits} Credits)`,
			order_id: order.order_id,
			prefill: order.prefill || {},
			handler: async (resp) => {
				try {
					const verified = await props.api.verifyRazorpayPayment(
						resp.razorpay_order_id,
						resp.razorpay_payment_id,
						resp.razorpay_signature
					);
					showNotice("ok", `Payment verified! ${verified.credits_granted} credits added (Balance: ${verified.balance_after}).`);
					await loadData();
				} catch (err) {
					showNotice("err", err.message || "Payment verification failed.");
				}
			},
			modal: {
				ondismiss: () => { busy.value = false; },
			},
		});
		rzp.open();
	} catch (e) {
		showNotice("err", e.message || "Unable to initiate Razorpay payment.");
	} finally {
		busy.value = false;
	}
}
</script>
