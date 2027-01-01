import type { components } from "./schema";

type Schemas = components["schemas"];

export type TicketSummary = Schemas["TicketSummary"];
export type TicketDetail = Schemas["TicketDetail"];
export type Message = Schemas["Message"];
export type CustomerContext = Schemas["CustomerContext"];
export type TransactionRecord = Schemas["TransactionRecord"];
export type StaffMember = Schemas["StaffMember"];
export type SystemInfo = Schemas["SystemInfo"];
export type RunDetail = Schemas["RunDetail"];
export type TimelineEvent = RunDetail["timeline"][number];
export type ToolCall = Schemas["ToolCallDetail"];
export type Chunk = Schemas["ChunkDetail"];
export type Citation = Schemas["CitationOut"];
export type RunListItem = Schemas["RunListItem"];
export type Proposal = Schemas["Proposal"];
export type ProposalDetail = Schemas["ProposalDetail"];
export type WaitingRun = Schemas["WaitingRun"];
export type OperationsSummary = Schemas["OperationsSummary"];
export type Timing = Schemas["Timing"];
export type EvaluationRun = Schemas["EvaluationRun"];
export type PolicyDocument = Schemas["PolicyDocument"];

export type RunStatus = RunDetail["status"];
export type TicketStatus = TicketSummary["status"];
export type ProposalStatus = Proposal["status"];
