/** @odoo-module **/

import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";

/**
 * Widget OWL 3 minimalista para mostrar el Número FUEC Generado
 * grande, en negro y centrado en un recuadro ajustado a su contenido.
 */
export class FuecNumberBanner extends Component {
    static template = "fuec.FuecNumberBanner";
    props = useProps();

    /** Lee el valor actual del campo directamente desde el registro reactivo de Odoo. */
    get value() {
        return this.props.record?.data?.[this.props.name] || "";
    }

    get hasValue() {
        return Boolean(this.value);
    }

    get formattedValue() {
        return this.hasValue ? this.value : "Pendiente por generar";
    }
}

export const fuecNumberBanner = {
    component: FuecNumberBanner,
    supportedTypes: ["char"],
};

registry.category("fields").add("fuec_number_banner", fuecNumberBanner);
