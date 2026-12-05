<!--
  Copyright (C) 2024 Nethesis S.r.l.
  SPDX-License-Identifier: GPL-3.0-or-later
-->
<template>
  <cv-grid fullWidth>
    <cv-row>
      <cv-column class="page-title">
        <h2>{{ $t("settings.title") }}</h2>
      </cv-column>
    </cv-row>
    <cv-row v-if="error.getConfiguration">
      <cv-column>
        <NsInlineNotification
          kind="error"
          :title="$t('action.get-configuration')"
          :description="error.getConfiguration"
          :showCloseButton="false"
        />
      </cv-column>
    </cv-row>
    <cv-row v-if="error.getStatus">
      <cv-column>
        <NsInlineNotification
          kind="error"
          :title="$t('action.get-status')"
          :description="error.getStatus"
          :showCloseButton="false"
        />
      </cv-column>
    </cv-row>
    <cv-row v-if="error.getAvailableInterfaces">
      <cv-column>
        <NsInlineNotification
          kind="error"
          :title="$t('action.get-available-interfaces')"
          :description="error.getAvailableInterfaces"
          :showCloseButton="false"
        />
      </cv-column>
    </cv-row>
    <cv-row>
      <cv-column>
        <cv-tile light>
          <cv-skeleton-text
            v-show="loading.getConfiguration"
            :paragraph="true"
            heading
            :line-count="10"
          ></cv-skeleton-text>
          <cv-form
            v-show="!loading.getConfiguration"
            @submit.prevent="configureModule"
          >
            <cv-tabs class="settings-tabs" @tab-selected="onTabSelected">
              <cv-tab
                :label="$t('settings.general_tab')"
                :selected="selectedTab === 'general'"
              >
                <NsTextInput
                  :label="$t('settings.fqdn')"
                  v-model.trim="fqdn"
                  :placeholder="$t('settings.fqdn')"
                  :disabled="loading.configureModule"
                  :invalid-message="error.fqdn"
                  :helperText="$t('settings.fqdn_helper')"
                  ref="fqdn"
                  @input="onFqdnChange"
                ></NsTextInput>
                <!-- let's encrypt toggle -->
                <NsToggle
                  value="letsEncrypt"
                  :label="
                    core.$t('apps_lets_encrypt.request_https_certificate')
                  "
                  v-model="isLetsEncryptEnabled"
                  :disabled="loading.configureModule"
                >
                  <template #tooltip>
                    <div class="mg-bottom-sm">
                      {{ core.$t("apps_lets_encrypt.lets_encrypt_tips") }}
                    </div>
                    <div class="mg-bottom-sm">
                      <cv-link @click="goToCertificates">
                        {{
                          core.$t("apps_lets_encrypt.go_to_tls_certificates")
                        }}
                      </cv-link>
                    </div>
                  </template>
                  <template slot="text-left">{{
                    core.$t("common.disabled")
                  }}</template>
                  <template slot="text-right">{{
                    core.$t("common.enabled")
                  }}</template>
                </NsToggle>
                <!-- disabling let's encrypt warning -->
                <NsInlineNotification
                  v-if="
                    isLetsEncryptCurrentlyEnabled &&
                    !isLetsEncryptEnabled &&
                    status
                  "
                  kind="warning"
                  :title="
                    core.$t('apps_lets_encrypt.lets_encrypt_disabled_warning')
                  "
                  :description="
                    core.$t(
                      'apps_lets_encrypt.lets_encrypt_disabled_warning_description',
                      {
                        node: status.node_ui_name
                          ? status.node_ui_name
                          : status.node,
                      }
                    )
                  "
                  :showCloseButton="false"
                />
                <NsComboBox
                  :title="$t('settings.interface')"
                  :options="interfaces"
                  :auto-highlight="true"
                  :label="
                    loading.getAvailableInterfaces
                      ? $t('common.loading')
                      : $t('settings.interface_placeholder')
                  "
                  :disabled="
                    loading.configureModule || loading.getAvailableInterfaces
                  "
                  :invalid-message="error.iface"
                  :acceptUserInput="false"
                  v-model="iface"
                  ref="iface"
                />
                <!-- public address -->
                <div class="flex flex-col">
                  <div class="flex">
                    <div class="bx--label mb-0">
                      {{
                        `${$t("settings.address")} (${core.$t(
                          "common.optional"
                        )})`
                      }}
                      <cv-interactive-tooltip
                        alignment="start"
                        direction="bottom"
                        class="info relative top-0.5"
                      >
                        <template slot="content">
                          {{ $t("settings.address_tooltip") }}
                        </template>
                      </cv-interactive-tooltip>
                    </div>
                    <cv-loading
                      v-if="loading.resolveFqdn"
                      small
                      class="mg-left-sm"
                    />
                  </div>
                  <cv-text-input
                    v-model="address"
                    :disabled="loading.configureModule"
                    :invalid-message="error.public_address"
                    :helperText="$t('settings.address_helper')"
                    ref="public_address"
                  />
                </div>
                <NsInlineNotification
                  v-if="addressAndInterfaceDontMatch"
                  kind="warning"
                  :title="$t('settings.address_and_iface_dont_match')"
                  :description="
                    $t('settings.address_and_iface_dont_match_message')
                  "
                  :showCloseButton="false"
                />
              </cv-tab>
              <cv-tab
                :label="core.$t('common.advanced')"
                :selected="selectedTab === 'advanced'"
              >
                <div class="advanced-content">
                  <NsTextInput
                    v-model="sipPort"
                    :label="$t('settings.sip_port')"
                    type="number"
                    min="1024"
                    max="9999"
                    :disabled="loading.configureModule"
                    :invalid-message="error.sip_port"
                    :helper-text="$t('settings.sip_port_helper')"
                    tooltipAlignment="start"
                    tooltipDirection="bottom"
                    ref="sip_port"
                  >
                    <template slot="tooltip">
                      {{ $t("settings.sip_port_tooltip") }}
                    </template>
                  </NsTextInput>
                  <NsTextInput
                    v-model="sipsPort"
                    :label="$t('settings.sips_port')"
                    type="number"
                    min="1024"
                    max="9999"
                    :disabled="loading.configureModule"
                    :invalid-message="error.sips_port"
                    :helper-text="$t('settings.sips_port_helper')"
                    tooltipAlignment="start"
                    tooltipDirection="bottom"
                    ref="sips_port"
                  >
                    <template slot="tooltip">
                      {{ $t("settings.sips_port_tooltip") }}
                    </template>
                  </NsTextInput>
                  <!-- local networks -->
                  <div>
                    <div class="bx--label">
                      {{ $t("settings.local_networks") }}
                      <cv-interactive-tooltip
                        alignment="start"
                        direction="bottom"
                        class="info relative top-0.5"
                      >
                        <template slot="content">
                          {{ $t("settings.local_networks_tooltip") }}
                        </template>
                      </cv-interactive-tooltip>
                    </div>
                  </div>
                  <cv-text-area
                    v-if="isBehindNat"
                    v-model="localNetworks"
                    :aria-label="$t('settings.local_networks')"
                    :placeholder="$t('settings.local_networks_placeholder')"
                    :helper-text="$t('settings.local_networks_helper')"
                    :invalid-message="error.local_networks"
                    :disabled="loading.configureModule"
                    :rows="4"
                    ref="local_networks"
                    class="local-networks"
                  />
                  <!-- without a public address the module ignores them -->
                  <NsInlineNotification
                    v-else
                    kind="info"
                    :title="$t('settings.local_networks_not_used')"
                    :description="
                      $t('settings.local_networks_not_used_description')
                    "
                    :showCloseButton="false"
                  />
                  <!-- proxy bypass -->
                  <div class="bypass-section">
                    <!-- the label is inline: keep it on its own line -->
                    <div>
                      <div class="bx--label">
                        {{ $t("settings.bypass_title") }}
                        <cv-interactive-tooltip
                          alignment="start"
                          direction="bottom"
                          class="info relative top-0.5"
                        >
                          <template slot="content">
                            {{ $t("settings.bypass_tooltip") }}
                          </template>
                        </cv-interactive-tooltip>
                      </div>
                    </div>
                    <NsInlineNotification
                      v-if="error.listInstances"
                      kind="error"
                      :title="$t('settings.bypass_cannot_load_instances')"
                      :description="error.listInstances"
                      :showCloseButton="false"
                    />
                    <NsInlineNotification
                      v-else-if="
                        !loading.listInstances && !bypassInstances.length
                      "
                      kind="info"
                      :title="$t('settings.bypass_no_instances')"
                      :description="
                        $t('settings.bypass_no_instances_description')
                      "
                      :showCloseButton="false"
                    />
                    <div
                      v-for="(source, index) in bypassSources"
                      :key="source.id"
                      class="bypass-row"
                    >
                      <NsTextInput
                        v-model.trim="source.address"
                        :label="$t('settings.bypass_address')"
                        :placeholder="$t('settings.bypass_address_placeholder')"
                        :disabled="loading.configureModule"
                        :invalid-message="source.error.address"
                        :ref="'bypass_address_' + index"
                        class="bypass-address"
                      />
                      <NsComboBox
                        v-model="source.moduleId"
                        :title="$t('settings.bypass_instance')"
                        :label="
                          loading.listInstances
                            ? $t('common.loading')
                            : $t('settings.bypass_instance_placeholder')
                        "
                        :options="bypassInstances"
                        :auto-highlight="true"
                        :acceptUserInput="false"
                        :disabled="
                          loading.configureModule || loading.listInstances
                        "
                        :invalid-message="source.error.moduleId"
                        class="bypass-instance"
                      />
                      <NsButton
                        kind="ghost"
                        size="field"
                        type="button"
                        :icon="TrashCan20"
                        :disabled="loading.configureModule"
                        class="bypass-remove"
                        @click.prevent="removeBypassSource(index)"
                        >{{ $t("settings.bypass_remove") }}</NsButton
                      >
                    </div>
                    <div
                      v-if="error.bypass_sources"
                      class="bx--form-requirement bypass-error"
                    >
                      {{ error.bypass_sources }}
                    </div>
                    <NsButton
                      kind="secondary"
                      size="field"
                      type="button"
                      :icon="Add20"
                      :disabled="
                        loading.configureModule ||
                        loading.listInstances ||
                        !bypassInstances.length
                      "
                      @click.prevent="addBypassSource"
                      >{{ $t("settings.bypass_add") }}</NsButton
                    >
                    <NsInlineNotification
                      v-if="isBypassChanged || isBypassChangeApplied"
                      kind="info"
                      :title="$t('settings.bypass_active_devices')"
                      :description="
                        $t('settings.bypass_active_devices_description', {
                          minutes: 2,
                        })
                      "
                      :showCloseButton="false"
                      class="mg-top-md"
                    />
                  </div>
                </div>
              </cv-tab>
            </cv-tabs>
            <NsInlineNotification
              v-if="validationErrorDetails.length"
              kind="error"
              :title="core.$t('apps_lets_encrypt.cannot_obtain_certificate')"
              :showCloseButton="false"
            >
              <template #description>
                <div class="flex flex-col gap-2">
                  <div
                    v-for="(detail, index) in validationErrorDetails"
                    :key="index"
                  >
                    {{ detail }}
                  </div>
                </div>
              </template>
            </NsInlineNotification>
            <NsInlineNotification
              v-if="error.configureModule"
              kind="error"
              :title="$t('action.configure-module')"
              :description="error.configureModule"
              :showCloseButton="false"
            />
            <NsButton
              kind="primary"
              :icon="Save20"
              :loading="loading.configureModule"
              :disabled="loading.configureModule"
              >{{ $t("settings.save") }}</NsButton
            >
          </cv-form>
        </cv-tile>
      </cv-column>
    </cv-row>
    <cv-row>
      <cv-column>
        <cv-tile light>
          <h4 class="mg-bottom-md">{{ $t("settings.alerts_title") }}</h4>
          <cv-skeleton-text
            v-if="loading.getConfiguration"
            :line-count="1"
          ></cv-skeleton-text>
          <cv-form v-else @submit.prevent="setAlerts">
            <NsToggle
              value="alertsEnabled"
              :label="$t('settings.alerts_toggle')"
              v-model="isAlertsEnabled"
              :disabled="loading.setAlerts"
            >
              <template #tooltip>
                <div class="mg-bottom-sm">
                  {{ $t("settings.alerts_description") }}
                </div>
                <ul class="alerts-list mg-bottom-sm">
                  <li>
                    <code>ServiceDown</code>:
                    {{ $t("settings.alerts_service_down") }}
                  </li>
                  <li>
                    <code>NethVoiceTrunkUnreachable</code>:
                    {{ $t("settings.alerts_trunk_unreachable") }}
                  </li>
                </ul>
                <div>{{ $t("settings.alerts_where") }}</div>
              </template>
              <template slot="text-left">{{
                core.$t("common.disabled")
              }}</template>
              <template slot="text-right">{{
                core.$t("common.enabled")
              }}</template>
            </NsToggle>
            <NsInlineNotification
              v-if="error.setAlerts"
              kind="error"
              :title="$t('action.set-alerts')"
              :description="error.setAlerts"
              :showCloseButton="false"
            />
            <NsButton
              kind="primary"
              :icon="Save20"
              :loading="loading.setAlerts"
              :disabled="loading.setAlerts"
              >{{ $t("settings.save") }}</NsButton
            >
          </cv-form>
        </cv-tile>
      </cv-column>
    </cv-row>
  </cv-grid>
</template>

<script>
import to from "await-to-js";
import { mapState } from "vuex";
import {
  QueryParamService,
  UtilService,
  TaskService,
  IconService,
  PageTitleService,
} from "@nethserver/ns8-ui-lib";

export default {
  name: "Settings",
  mixins: [
    TaskService,
    IconService,
    UtilService,
    QueryParamService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("settings.title") + " - " + this.appName;
  },
  data() {
    return {
      q: {
        page: "settings",
      },
      urlCheckInterval: null,
      config: null,
      fqdn: "",
      address: "",
      resolvedIp: "",
      iface: "",
      sipPort: "5060",
      sipsPort: "5061",
      // proxy bypass: rows of the form and SIP providers of the cluster
      bypassSources: [],
      bypassSourceId: 0,
      // saved list, to tell when the form differs from it
      savedBypassSources: [],
      // the last save changed the list
      isBypassChangeApplied: false,
      sipProviders: [],
      selectedTab: "general",
      // local networks, one per line
      localNetworks: "",
      savedLocalNetworks: [],
      fqdnTimeout: 0,
      isLetsEncryptEnabled: false,
      isLetsEncryptCurrentlyEnabled: false,
      isAlertsEnabled: false,
      // saved value, restored on the toggle when set-alerts fails
      isAlertsEnabledSaved: false,
      validationErrorDetails: [],
      status: null,
      loading: {
        getConfiguration: false,
        configureModule: false,
        getAvailableInterfaces: false,
        resolveFqdn: false,
        getStatus: false,
        setAlerts: false,
        listInstances: false,
      },
      interfaces: [],
      error: {
        getConfiguration: "",
        configureModule: "",
        getAvailableInterfaces: "",
        fqdn: "",
        address: "",
        public_address: "",
        iface: "",
        sip_port: "",
        sips_port: "",
        local_networks: "",
        bypass_sources: "",
        listInstances: "",
        getStatus: "",
        setAlerts: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core", "appName"]),
    addressAndInterfaceDontMatch() {
      return this.address && this.iface && this.address !== this.iface;
    },
    // with a public address the proxy is behind NAT: local networks apply
    isBehindNat() {
      return !!this.address && this.address !== this.iface;
    },
    localNetworksList() {
      return this.localNetworks
        .split(/[\s,]+/)
        .filter((network) => network !== "");
    },
    // the complete rows of the form differ from the saved list
    isBypassChanged() {
      const current = this.bypassSources
        .filter((source) => source.address && source.moduleId)
        .map((source) => this.bypassSourceKey(source.address, source.moduleId))
        .sort();
      const saved = [...this.savedBypassSources].sort();
      return current.join(",") !== saved.join(",");
    },
    // NethVoice instances running on the node of the proxy: the only ones
    // the firewall can redirect the traffic to
    bypassInstances() {
      if (!this.status) {
        return [];
      }
      return this.sipProviders
        .filter(
          (provider) =>
            provider.node_id &&
            provider.module_id &&
            String(provider.node_id) === String(this.status.node)
        )
        .map((provider) => ({
          name: provider.module_id,
          label: provider.ui_name
            ? `${provider.ui_name} (${provider.module_id})`
            : provider.module_id,
          value: provider.module_id,
        }));
    },
  },
  watch: {
    interfaces() {
      this.updateIfaceValue();
    },
    config() {
      this.updateIfaceValue();
    },
  },
  beforeRouteEnter(to, from, next) {
    next((vm) => {
      vm.watchQueryData(vm);
      vm.urlCheckInterval = vm.initUrlBindingForApp(vm, vm.q.page);
    });
  },
  beforeRouteLeave(to, from, next) {
    clearInterval(this.urlCheckInterval);
    next();
  },
  created() {
    this.getConfiguration();
    this.getAvailableInterfaces();
    this.getStatus();
    this.listInstances();
  },
  methods: {
    async getConfiguration() {
      this.loading.getConfiguration = true;
      this.error.getConfiguration = "";
      const taskAction = "get-configuration";
      const eventId = this.getUuid();

      // register to task error
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.getConfigurationAborted
      );

      // register to task completion
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.getConfigurationCompleted
      );

      const res = await to(this.createGetConfigurationTask(eventId));
      const err = res[0];

      if (err) {
        console.error(`error creating task ${taskAction}`, err);
        this.error.getConfiguration = this.getErrorMessage(err);
        this.loading.getConfiguration = false;
        return;
      }
    },
    getConfigurationAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.error.getConfiguration = this.$t("error.generic_error");
      this.loading.getConfiguration = false;
    },
    getConfigurationCompleted(taskContext, taskResult) {
      const config = taskResult.output;
      this.config = config;
      this.fqdn = config.fqdn;
      this.isLetsEncryptEnabled = config.lets_encrypt;
      this.isLetsEncryptCurrentlyEnabled = config.lets_encrypt;
      this.isAlertsEnabled = !!config.alerts_enabled;
      this.isAlertsEnabledSaved = this.isAlertsEnabled;
      this.sipPort = String(config.sip_port || 5060);
      this.sipsPort = String(config.sips_port || 5061);
      this.savedLocalNetworks = config.local_networks || [];
      this.localNetworks = this.savedLocalNetworks.join("\n");
      this.bypassSources = (config.bypass_sources || []).map((source) =>
        this.newBypassSource(source.address, source.module_id)
      );
      this.savedBypassSources = (config.bypass_sources || []).map((source) =>
        this.bypassSourceKey(source.address, source.module_id)
      );

      // this.iface is set on get-available-interfaces completion

      if (config.addresses.public_address) {
        this.address = config.addresses.public_address;
      } else {
        this.resolveFqdn();
      }
      this.loading.getConfiguration = false;

      // focus first configuration field
      this.focusElement("fqdn");
    },
    createGetConfigurationTask(eventId) {
      const taskAction = "get-configuration";

      return this.createModuleTaskForApp(this.instanceName, {
        action: taskAction,
        extra: {
          title: this.$t("action." + taskAction),
          isNotificationHidden: true,
          eventId,
        },
      });
    },
    validateConfigureModule() {
      this.clearErrors(this);
      this.validationErrorDetails = [];
      let isValidationOk = true;

      if (!this.fqdn) {
        this.error.fqdn = this.$t("common.required");

        if (isValidationOk) {
          this.focusElement("fqdn");
          isValidationOk = false;
        }
      } else if (this.fqdn.endsWith(".invalid")) {
        this.error.fqdn = this.$t("error.invalid_fqdn");

        if (isValidationOk) {
          this.focusElement("fqdn");
          isValidationOk = false;
        }
      }

      if (!this.iface) {
        this.error.iface = this.$t("common.required");
        isValidationOk = false;
      }

      if (this.address && this.address === this.iface) {
        this.error.public_address = this.$t(
          "error.address_cannot_be_same_as_iface"
        );

        if (isValidationOk) {
          this.focusElement("public_address");
          isValidationOk = false;
        }
      }

      // SIP ports: 1024-9999 (below the RTP range), different, not the local
      // listeners 6060/6061
      const ports = { sip_port: this.sipPort, sips_port: this.sipsPort };
      for (const [field, value] of Object.entries(ports)) {
        const port = Number(value);
        let portError = "";

        if (!Number.isInteger(port) || port < 1024 || port > 9999) {
          portError = this.$t("settings.port_invalid");
        } else if (port === 6060 || port === 6061) {
          portError = this.$t(`settings.${field}_reserved`);
        } else if (field === "sips_port" && port === Number(this.sipPort)) {
          portError = this.$t("settings.sip_ports_must_differ");
        }

        if (portError) {
          this.error[field] = portError;
          this.selectedTab = "advanced";

          if (isValidationOk) {
            this.focusElement(field);
            isValidationOk = false;
          }
        }
      }

      // Local networks: IPv4 networks in CIDR format, used behind NAT only.
      // A saved network is not checked: the server accepted it, also in a
      // format this form does not know, and it must not block the other
      // settings
      if (this.isBehindNat) {
        const invalidNetwork = this.localNetworksList.find(
          (network) =>
            !this.savedLocalNetworks.includes(network) &&
            !this.isIpv4Network(network)
        );

        if (invalidNetwork) {
          this.error.local_networks = this.$t(
            "settings.local_network_invalid",
            { network: invalidNetwork }
          );
          this.selectedTab = "advanced";

          if (isValidationOk) {
            this.focusElement("local_networks");
            isValidationOk = false;
          }
        }
      }

      // Proxy bypass: IPv4 addresses, each one listed once, with an instance
      const ipv4 =
        /^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$/;
      const seenAddresses = [];
      this.bypassSources.forEach((source, index) => {
        source.error.address = "";
        source.error.moduleId = "";

        if (!source.address) {
          source.error.address = this.$t("common.required");
        } else if (
          !ipv4.test(source.address) ||
          !this.isDeviceAddress(source.address)
        ) {
          source.error.address = this.$t("settings.bypass_address_invalid");
        } else if (seenAddresses.includes(source.address)) {
          source.error.address = this.$t("settings.bypass_source_duplicated");
        }
        seenAddresses.push(source.address);

        if (!source.moduleId) {
          source.error.moduleId = this.$t("settings.bypass_instance_required");
        }

        if (source.error.address || source.error.moduleId) {
          this.selectedTab = "advanced";

          if (isValidationOk) {
            if (source.error.address) {
              this.focusBypassAddress(index);
            }
            isValidationOk = false;
          }
        }
      });
      return isValidationOk;
    },
    bypassSourceKey(address, moduleId) {
      return address + ":" + moduleId;
    },
    newBypassSource(address = "", moduleId = "") {
      this.bypassSourceId += 1;
      return {
        id: this.bypassSourceId,
        address,
        moduleId,
        error: { address: "", moduleId: "" },
      };
    },
    addBypassSource() {
      // with a single instance there is nothing to choose
      const moduleId =
        this.bypassInstances.length === 1 ? this.bypassInstances[0].value : "";
      this.bypassSources.push(this.newBypassSource("", moduleId));
      this.focusBypassAddress(this.bypassSources.length - 1);
    },
    focusBypassAddress(index) {
      // a ref inside v-for is an array, which focusElement() cannot focus
      this.$nextTick(() => {
        const ref = this.$refs["bypass_address_" + index];
        const input = Array.isArray(ref) ? ref[0] : ref;
        if (input) {
          input.focus();
        }
      });
    },
    removeBypassSource(index) {
      this.bypassSources.splice(index, 1);
      this.error.bypass_sources = "";
    },
    async listInstances() {
      this.loading.listInstances = true;
      this.error.listInstances = "";
      const taskAction = "list-service-providers";
      const eventId = this.getUuid();

      // register to task error
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.listInstancesAborted
      );

      // register to task completion
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.listInstancesCompleted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: taskAction,
          data: {
            service: "sip",
            transport: "udp",
          },
          extra: {
            title: this.$t("action." + taskAction),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];

      if (err) {
        console.error(`error creating task ${taskAction}`, err);
        this.error.listInstances = this.getErrorMessage(err);
        this.loading.listInstances = false;
      }
    },
    listInstancesAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.error.listInstances = this.$t("error.generic_error");
      this.loading.listInstances = false;
    },
    listInstancesCompleted(taskContext, taskResult) {
      this.sipProviders = taskResult.output || [];
      this.loading.listInstances = false;
    },
    onTabSelected(index) {
      this.selectedTab = index === 1 ? "advanced" : "general";
    },
    // a.b.c.d/prefix with no bits set after the prefix, as the server asks
    isIpv4Network(network) {
      const match =
        /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?:\/(\d{1,2}))?$/.exec(
          network
        );

      if (!match) {
        return false;
      }
      const octets = match.slice(1, 5).map(Number);
      // as the server does, an address without prefix is a single host
      const prefix = match[5] === undefined ? 32 : Number(match[5]);

      // prefix 0 would treat every device as local
      if (octets.some((octet) => octet > 255) || prefix < 1 || prefix > 32) {
        return false;
      }
      const value = octets.reduce((sum, octet) => sum * 256 + octet, 0);
      return value % 2 ** (32 - prefix) === 0;
    },
    // not 0.x, loopback, link-local, multicast or reserved, as the server asks
    isDeviceAddress(address) {
      const [first, second] = address.split(".").map(Number);
      return (
        first !== 0 &&
        first !== 127 &&
        first < 224 &&
        !(first === 169 && second === 254)
      );
    },
    getValidationErrorField(validationError) {
      // error field could be "parameters.fieldName", let's take "fieldName" only
      const fieldTokens = validationError.field.split(".");
      return fieldTokens[fieldTokens.length - 1];
    },
    onFqdnChange() {
      if (this.fqdnTimeout) {
        clearTimeout(this.fqdnTimeout);
      }

      if (this.fqdn) {
        this.loading.resolveFqdn = true;

        this.fqdnTimeout = setTimeout(() => {
          this.resolveFqdn();
        }, 1000);
      } else {
        this.loading.resolveFqdn = false;
      }
    },
    resolveFqdn() {
      fetch(`https://dns.google/resolve?name=${encodeURIComponent(this.fqdn)}`)
        .then((response) => response.json())
        .then((data) => {
          if (data.Answer && data.Answer.length > 0) {
            for (let record of data.Answer) {
              if (record.type === 1) {
                this.resolvedIp = record.data;
                break;
              }
            }

            // set public address only if different from selected interface
            if (this.resolvedIp !== this.iface) {
              this.address = this.resolvedIp;
            }
          } else {
            this.resolvedIp = "";
          }
        })
        .catch((error) => {
          console.error("Error resolving fqdn", error);
        })
        .finally(() => {
          this.loading.resolveFqdn = false;
        });
    },
    async getAvailableInterfaces() {
      this.loading.getAvailableInterfaces = true;

      const taskAction = "get-available-interfaces";
      const eventId = this.getUuid();

      // register to task error
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.getAvailableInterfacesAborted
      );

      // register to task completion
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.getAvailableInterfacesCompleted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: taskAction,
          data: {
            excluded_interfaces: ["lo", "wg0"],
            excluded_families: ["inet6"],
          },
          extra: {
            title: this.$t("action." + taskAction),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];

      if (err) {
        console.error(`error creating task ${taskAction}`, err);
        this.error.getAvailableInterfaces = this.getErrorMessage(err);
        this.loading.getAvailableInterfaces = false;
        return;
      }
    },
    getAvailableInterfacesCompleted(taskContext, taskResult) {
      const interfaces = [];

      for (const iface of taskResult.output.data) {
        if (!iface.addresses || iface.addresses.length === 0) {
          continue;
        }
        const interfacesAddress = iface.addresses[0].address;
        const label = `${iface.name} - ${interfacesAddress}`;

        interfaces.push({
          name: iface.name,
          label: label,
          value: interfacesAddress,
        });
      }
      this.interfaces = interfaces;
      this.loading.getAvailableInterfaces = false;
    },
    getAvailableInterfacesAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.error.getAvailableInterfaces = this.$t("error.generic_error");
      this.loading.getAvailableInterfaces = false;
      this.getConfiguration();
    },
    configureModuleValidationFailed(validationErrors) {
      this.loading.configureModule = false;

      for (const validationError of validationErrors) {
        if (validationError.details) {
          // show inline error notification with details
          this.validationErrorDetails = validationError.details
            .split("\n")
            .filter((detail) => detail.trim() !== "");
        } else if (validationError.field.startsWith("bypass_sources")) {
          // the errors of the proxy bypass list share one message
          this.error.bypass_sources = this.$t(
            "settings." + validationError.error
          );
          this.selectedTab = "advanced";
        } else {
          let field = this.getValidationErrorField(validationError);

          if (field !== "(root)") {
            // set i18n error message
            this.error[field] = this.$t("settings." + validationError.error);

            if (
              field === "sip_port" ||
              field === "sips_port" ||
              field === "local_networks"
            ) {
              this.selectedTab = "advanced";
            }
          }
        }
      }
    },
    async configureModule() {
      const isValidationOk = this.validateConfigureModule();
      if (!isValidationOk) {
        return;
      }

      this.loading.configureModule = true;
      this.error.configureModule = "";
      const taskAction = "configure-module";
      const eventId = this.getUuid();
      // register to task error
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.configureModuleAborted
      );

      // register to task validation
      this.core.$root.$once(
        `${taskAction}-validation-failed-${eventId}`,
        this.configureModuleValidationFailed
      );

      // register to task completion
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.configureModuleCompleted
      );

      // build data payload
      let dataPayload = {
        fqdn: this.fqdn,
        addresses: {
          address: this.iface,
        },
        lets_encrypt: this.isLetsEncryptEnabled,
        sip_port: Number(this.sipPort),
        sips_port: Number(this.sipsPort),
        bypass_sources: this.bypassSources.map((source) => ({
          address: source.address,
          module_id: source.moduleId,
        })),
      };

      // check if public_address exists and is different from local ip address
      if (this.address && this.address !== this.iface) {
        dataPayload.addresses.public_address = this.address;
        dataPayload.local_networks = this.localNetworksList;
      }

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: taskAction,
          data: dataPayload,
          extra: {
            title: this.$t("settings.configure_instance", {
              instance: this.instanceName,
            }),
            description: this.$t("common.processing"),
            eventId,
          },
        })
      );
      const err = res[0];

      if (err) {
        console.error(`error creating task ${taskAction}`, err);
        this.error.configureModule = this.getErrorMessage(err);
        this.loading.configureModule = false;
        return;
      }
    },
    configureModuleAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.error.configureModule = this.$t("error.generic_error");
      this.loading.configureModule = false;
    },
    configureModuleCompleted() {
      this.loading.configureModule = false;
      // keep the notice about active devices after the list is reloaded
      this.isBypassChangeApplied =
        this.isBypassChangeApplied || this.isBypassChanged;

      // reload configuration
      this.getConfiguration();
    },
    async getStatus() {
      this.loading.getStatus = true;
      this.error.getStatus = "";
      const taskAction = "get-status";
      const eventId = this.getUuid();

      // register to task error
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.getStatusAborted
      );

      // register to task completion
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.getStatusCompleted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: taskAction,
          extra: {
            title: this.$t("action." + taskAction),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];

      if (err) {
        console.error(`error creating task ${taskAction}`, err);
        this.error.getStatus = this.getErrorMessage(err);
        this.loading.getStatus = false;
        return;
      }
    },
    getStatusAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.error.getStatus = this.$t("error.generic_error");
      this.loading.getStatus = false;
    },
    getStatusCompleted(taskContext, taskResult) {
      this.status = taskResult.output;
      this.loading.getStatus = false;
    },
    async setAlerts() {
      this.loading.setAlerts = true;
      this.error.setAlerts = "";
      const taskAction = "set-alerts";
      const eventId = this.getUuid();

      // register to task error
      this.core.$root.$once(
        `${taskAction}-aborted-${eventId}`,
        this.setAlertsAborted
      );

      // register to task completion
      this.core.$root.$once(
        `${taskAction}-completed-${eventId}`,
        this.setAlertsCompleted
      );

      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: taskAction,
          data: {
            alerts_enabled: this.isAlertsEnabled,
          },
          extra: {
            title: this.$t("action." + taskAction),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      const err = res[0];

      if (err) {
        console.error(`error creating task ${taskAction}`, err);
        this.error.setAlerts = this.getErrorMessage(err);
        this.isAlertsEnabled = this.isAlertsEnabledSaved;
        this.loading.setAlerts = false;
        return;
      }
    },
    setAlertsAborted(taskResult, taskContext) {
      console.error(`${taskContext.action} aborted`, taskResult);
      this.error.setAlerts = this.$t("error.generic_error");
      this.isAlertsEnabled = this.isAlertsEnabledSaved;
      this.loading.setAlerts = false;
    },
    setAlertsCompleted() {
      this.isAlertsEnabledSaved = this.isAlertsEnabled;
      this.loading.setAlerts = false;
    },
    goToCertificates() {
      this.core.$router.push("/settings/tls-certificates");
    },
    updateIfaceValue() {
      if (
        this.interfaces &&
        this.interfaces.length &&
        this.config &&
        this.config.addresses.address &&
        this.config.addresses.address !== "127.0.0.1"
      ) {
        this.$nextTick(() => {
          this.iface = this.config.addresses.address;
        });
      }
    },
  },
};
</script>

<style scoped lang="scss">
@import "../styles/carbon-utils";

.settings-tabs {
  margin-bottom: $spacing-05;
}

.settings-tabs ::v-deep .bx--tabs__nav,
.settings-tabs ::v-deep .bx--tabs-trigger {
  background: transparent;
}

// same width as the other form fields
.advanced-content {
  max-width: 38rem;
}

// the label with the tooltip is above the field
.local-networks ::v-deep label {
  display: none;
}

.bypass-section {
  margin-bottom: $spacing-05;
}

// address, instance and remove button on one line, stacked on small screens
.bypass-row {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  column-gap: $spacing-05;

  .bypass-address,
  .bypass-instance {
    flex: 1 1 12rem;
  }

  // The label of the text input sits in a block wrapper, whose line box is
  // taller than the label: as a flex container it gets the height of the
  // label, like the one of the combo box
  .bypass-address ::v-deep > div:first-child {
    display: flex;
  }

  // align the button with the fields, below their labels
  .bypass-remove {
    margin-top: 1.5rem;
    margin-bottom: $spacing-05;
  }
}

.bypass-error {
  display: block;
  max-height: none;
  margin-bottom: $spacing-05;
  color: #da1e28;
}

.alerts-list {
  list-style: disc;
  padding-left: 1.5rem;
}

.input-label {
  font-size: 12px;
  color: #525252;
}
.label-and-loading {
  display: flex;
  align-items: center;
}

.loading-icon {
  margin-left: 10px;
}
</style>
