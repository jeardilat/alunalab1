/** @odoo-module **/

import { Component, onWillUnmount, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

/**
 * Widget OWL 3 para copiar el enlace público con token del Portal FUEC
 * o compartirlo directamente por WhatsApp en un solo clic.
 */
export class FuecSharePortal extends Component {
    static template = "fuec.FuecSharePortal";
    props = useProps();

    setup() {
        this.notification = useService("notification");
        this.state = proxy({ copied: false });
        this.resetTimer = null;

        onWillUnmount(() => {
            if (this.resetTimer) {
                clearTimeout(this.resetTimer);
            }
        });
    }

    get portalUrl() {
        return this.props.record?.data?.[this.props.name] || "";
    }

    get hasUrl() {
        return Boolean(this.portalUrl);
    }

    get fuecNumber() {
        return (
            this.props.record?.data?.generated_fuec_number ||
            this.props.record?.data?.name ||
            ""
        );
    }

    get licensePlate() {
        return this.props.record?.data?.license_plate || "";
    }

    /** Copia la URL con token del portal al portapapeles y muestra notificación. */
    async onCopyLink() {
        if (!this.hasUrl) {
            return;
        }
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                await navigator.clipboard.writeText(this.portalUrl);
            } else {
                const tempInput = document.createElement("textarea");
                tempInput.value = this.portalUrl;
                document.body.appendChild(tempInput);
                tempInput.select();
                document.execCommand("copy");
                document.body.removeChild(tempInput);
            }

            this.state.copied = true;
            this.notification.add(
                "Enlace del Portal FUEC copiado. ¡Listo para pegar y compartir!",
                { type: "success" }
            );

            if (this.resetTimer) {
                clearTimeout(this.resetTimer);
            }
            this.resetTimer = setTimeout(() => {
                this.state.copied = false;
            }, 2200);
        } catch {
            this.notification.add(
                "No se pudo copiar el enlace automáticamente. Intenta desde Ver en Portal.",
                { type: "warning" }
            );
        }
    }

    /** Abre WhatsApp Web / App con el mensaje prearmado y el enlace público del FUEC. */
    onShareWhatsApp() {
        if (!this.hasUrl) {
            return;
        }
        const plateText = this.licensePlate ? ` | Placa: ${this.licensePlate}` : "";
        const message =
            `Hola, te comparto el enlace de verificación oficial del FUEC N° ${this.fuecNumber}${plateText}:\n` +
            `${this.portalUrl}`;
        const whatsappUrl = `https://wa.me/?text=${encodeURIComponent(message)}`;
        window.open(whatsappUrl, "_blank", "noopener,noreferrer");
    }
}

export const fuecSharePortal = {
    component: FuecSharePortal,
    supportedTypes: ["char"],
};

registry.category("fields").add("fuec_share_portal", fuecSharePortal);
