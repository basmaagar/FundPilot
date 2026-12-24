"""Services shared by every Streamlit page. One module, so one cached object: two pages that each defined their own cached
get_delivery() would start two callback servers on the same port."""
import os

import streamlit as st

from delivery import DeliveryServer, from_env as delivery_from_env


@st.cache_resource
def get_delivery():
    """Delivery of approved packs and notes (n8n webhook + SMTP fallback) and the small server n8n calls back. Disabled without config."""
    d = delivery_from_env()
    if not d.enabled:
        return d
    try:
        DeliveryServer(d, host=os.environ.get("FUNDPILOT_DELIVERY_HOST", "127.0.0.1"),
                       port=int(os.environ.get("FUNDPILOT_DELIVERY_PORT", "8766"))).start()
    except OSError as e:                                    # port already used (another Streamlit session): sending still works
        st.warning(f"The delivery callback server could not start ({e}). n8n will not be able to report back.")
    return d
