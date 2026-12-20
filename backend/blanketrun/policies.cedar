// Blanket Run authorization policies (Cedar).
// Every API call is checked against these before it touches the database.
// Principal: User, with attributes role ("volunteer" | "shelter" | "coordinator" | "public"),
//            name (volunteer name) and shelterId (for shelter caretakers).

// Anyone, signed in or not, can see the live board, track a donated bundle,
// and report people sleeping in the cold. Speed matters more than accounts here.
@id("public-read-and-report")
permit (
  principal,
  action in [Action::"read", Action::"track", Action::"reportStreet"],
  resource
);

// Volunteers plan and claim runs.
@id("volunteers-claim")
permit (
  principal,
  action in [Action::"claim", Action::"planRun", Action::"claimRun"],
  resource
)
when { principal.role == "volunteer" };

// Volunteers move only their own runs forward.
@id("volunteers-own-runs")
permit (
  principal,
  action in [
    Action::"pickup", Action::"deliver", Action::"release",
    Action::"reroute", Action::"shareLocation", Action::"checkIn"
  ],
  resource is Claim
)
when { principal.role == "volunteer" && resource.volunteer == principal.name };

// A shelter caretaker manages only their own shelter: its needs, its messages,
// and the handoff code that proves a delivery reached it.
@id("caretakers-own-shelter")
permit (
  principal,
  action in [Action::"updateNeeds", Action::"viewHandoffCode", Action::"rotateCode", Action::"parseMessage"],
  resource is Shelter
)
when { principal.role == "shelter" && resource.id == principal.shelterId };

// Coordinators run the night.
@id("coordinators-all")
permit (principal, action, resource)
when { principal.role == "coordinator" };

// Nobody, not even a coordinator, can read a shelter's handoff code from a
// volunteer account: a driver must hear it from the caretaker in person.
@id("drivers-never-see-codes")
forbid (principal, action == Action::"viewHandoffCode", resource)
when { principal.role == "volunteer" };
