

import streamlit as st

st.set_page_config(
    page_title="Gitcontainer",
    page_icon="🐳",
    layout="wide",
)

pages = {
    "Gitcontainer Workflow": [
        st.Page(
            "pages/1_Gitcontainer_Dashboard.py",
            title="Gitcontainer Dashboard",
            icon="🏠",
            default=True,
        ),
        st.Page(
            "pages/2_Repository_Analysis.py",
            title="Repository Analysis",
            icon="🔍",
        ),
        st.Page(
            "pages/3_Dependency_Testing.py",
            title="Dependency Testing",
            icon="🧪",
        ),
        st.Page(
            "pages/4_Dockerfile_Generator.py",
            title="Dockerfile Generator",
            icon="📄",
        ),
        st.Page(
            "pages/5_Docker_Image_Builder.py",
            title="Docker Image Builder",
            icon="🐳",
        ),
        st.Page(
            "pages/6_Container_Runtime_Verification.py",
            title="Container Runtime Verification",
            icon="🚀",
        ),
    ],
}

navigation = st.navigation(pages)
navigation.run()
