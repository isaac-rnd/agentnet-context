"""Package the dependency-free extension into an unsigned VSIX for local installation."""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import json
import sys

ROOT=Path(__file__).resolve().parents[1]
TYPES="""<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="vsixmanifest" ContentType="text/xml"/>
<Default Extension="json" ContentType="application/json"/>
<Default Extension="js" ContentType="application/javascript"/>
<Default Extension="md" ContentType="text/markdown"/>
<Default Extension="txt" ContentType="text/plain"/>
</Types>"""


def package(dest):
    src=ROOT/"vscode"
    data=json.loads((src/"package.json").read_text())
    manifest=f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
<Metadata><Identity Language="en-US" Id="{data['name']}" Version="{data['version']}" Publisher="{data['publisher']}"/>
<DisplayName>AgentNet Context</DisplayName><Description>Explore business rules and code locally.</Description>
<Categories>Other</Categories><Properties>
<Property Id="Microsoft.VisualStudio.Code.Engine" Value="{data['engines']['vscode']}"/>
<Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace"/>
<Property Id="Microsoft.VisualStudio.Code.EnabledApiProposals" Value=""/>
</Properties></Metadata>
<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
<Dependencies/><Assets>
<Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
<Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
<Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true"/>
</Assets></PackageManifest>"""
    dest.parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(dest,"w",ZIP_DEFLATED) as z:
        z.writestr("extension.vsixmanifest",manifest)
        z.writestr("[Content_Types].xml",TYPES)
        for name in ["package.json","extension.js","README.md"]:
            z.write(src/name,"extension/"+name)
        z.write(ROOT/"LICENSE","extension/LICENSE.txt")


if __name__=="__main__":
    package(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"dist/agentnet-context-1.1.0.vsix")
